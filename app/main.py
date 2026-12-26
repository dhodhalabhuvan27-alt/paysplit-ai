import csv
import io
from contextlib import asynccontextmanager
from datetime import date
from typing import List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auditor import run_audit_pipeline
from app.database import get_db, init_db
from app.extractor import InvoiceData, compute_content_hash, extract_invoice_from_bytes
from app.models import AuditFlag, Invoice, LineItem, Split
from app.paypal_client import create_paypal_order
from mcp_server.fx_audit_server import get_live_fx_rate


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize database tables on startup
    init_db()
    yield


app = FastAPI(
    title="PaySplit AI v2 — Multi-Currency Invoice & Expense Auditor",
    description="Automated invoice auditor and multi-currency PayPal settlement engine.",
    version="2.0.0",
    lifespan=lifespan
)

# Enable CORS for frontend integrations
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Request & Response Schemas ---
class ParticipantSplitRequest(BaseModel):
    participant_email: str
    share_ratio: Optional[float] = None
    custom_amount: Optional[float] = None


class SplitCalculationRequest(BaseModel):
    participants: List[ParticipantSplitRequest]
    target_currency: str = "USD"


# --- 1. Health Check Endpoint ---
@app.get("/health", tags=["System"])
def health_check(db: Session = Depends(get_db)):
    """Health check endpoint for Render zero-downtime deployment."""
    try:
        db.execute(text("SELECT 1"))
        db_status = "connected"
    except Exception as e:
        db_status = f"unhealthy: {str(e)}"
    return {
        "status": "ok",
        "db": db_status
    }


# --- 2. Invoice Upload & Audit ---
@app.post("/api/invoices/upload", tags=["Invoices"])
async def upload_invoice(
    file: UploadFile = File(...),
    target_currency: Optional[str] = Form("USD"),
    db: Session = Depends(get_db)
):
    """
    Extracts structured line items from receipt/invoice, saves to database,
    and executes deterministic + anomaly audit checks.
    """
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty."
        )

    content_hash = compute_content_hash(file_bytes)

    # 1. Structured extraction via Gemini / heuristic fallback
    invoice_data: InvoiceData = extract_invoice_from_bytes(file_bytes, file.filename or "receipt.jpg")

    # 2. Run Audit Pipeline
    detected_flags = run_audit_pipeline(
        db=db,
        invoice_data=invoice_data,
        content_hash=content_hash,
        target_currency=target_currency
    )

    # 3. Persist Invoice
    db_invoice = Invoice(
        vendor_name=invoice_data.vendor_name,
        invoice_date=invoice_data.invoice_date,
        currency=invoice_data.currency.upper(),
        subtotal=invoice_data.subtotal,
        tax=invoice_data.tax,
        total=invoice_data.total,
        content_hash=content_hash
    )
    db.add(db_invoice)
    db.flush()  # generates db_invoice.id

    # Persist Line Items
    for item in invoice_data.line_items:
        db_item = LineItem(
            invoice_id=db_invoice.id,
            description=item.description,
            quantity=item.quantity,
            unit_price=item.unit_price,
            line_total=item.line_total
        )
        db.add(db_item)

    # Persist Audit Flags
    for flag in detected_flags:
        db_flag = AuditFlag(
            invoice_id=db_invoice.id,
            flag_type=flag["flag_type"],
            severity=flag["severity"],
            details=flag["details"]
        )
        db.add(db_flag)

    db.commit()
    db.refresh(db_invoice)

    return {
        "invoice_id": db_invoice.id,
        "content_hash": content_hash,
        "extracted_data": invoice_data.model_dump(),
        "audit_flags": detected_flags
    }


# --- 3. Pre-Split Audit Review ---
@app.get("/api/invoices/{invoice_id}/audit", tags=["Invoices"])
def get_invoice_audit(invoice_id: str, db: Session = Depends(get_db)):
    """Retrieves invoice details, extracted line items, FX rates, and audit warnings."""
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    fx_breakdown = {
        "USD": get_live_fx_rate(invoice.currency, "USD"),
        "INR": get_live_fx_rate(invoice.currency, "INR"),
        "MUR": get_live_fx_rate(invoice.currency, "MUR")
    }

    return {
        "invoice_id": invoice.id,
        "vendor_name": invoice.vendor_name,
        "invoice_date": invoice.invoice_date,
        "currency": invoice.currency,
        "subtotal": float(invoice.subtotal),
        "tax": float(invoice.tax),
        "total": float(invoice.total),
        "line_items": [
            {
                "id": item.id,
                "description": item.description,
                "quantity": float(item.quantity),
                "unit_price": float(item.unit_price),
                "line_total": float(item.line_total)
            }
            for item in invoice.line_items
        ],
        "fx_rates": fx_breakdown,
        "audit_flags": [
            {
                "id": flag.id,
                "flag_type": flag.flag_type,
                "severity": flag.severity,
                "details": flag.details,
                "resolved": flag.resolved
            }
            for flag in invoice.audit_flags
        ]
    }


# --- 4. Multi-Currency Split & PayPal Settlement ---
@app.post("/api/invoices/{invoice_id}/split", tags=["Settlement"])
def split_invoice(
    invoice_id: str,
    payload: SplitCalculationRequest,
    db: Session = Depends(get_db)
):
    """
    Computes participant shares, applies live FX conversion across INR/MUR/USD,
    and generates PayPal Sandbox payment requests.
    """
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    if not payload.participants:
        raise HTTPException(status_code=400, detail="Participant list cannot be empty.")

    # Fetch live conversion rate from invoice currency to target currency
    fx_info = get_live_fx_rate(invoice.currency, payload.target_currency)
    fx_rate = fx_info["mid_market_rate"]

    total_amount = float(invoice.total)
    num_participants = len(payload.participants)

    # Compute individual shares
    splits_summary = []
    for participant in payload.participants:
        if participant.custom_amount is not None:
            original_share = participant.custom_amount
        elif participant.share_ratio is not None:
            original_share = round(total_amount * participant.share_ratio, 2)
        else:
            original_share = round(total_amount / num_participants, 2)

        converted_share = round(original_share * fx_rate, 2)

        # Trigger PayPal order creation
        order_id, approve_link = create_paypal_order(
            person_identifier=participant.participant_email,
            amount=converted_share,
            currency=payload.target_currency,
            description=f"PaySplit settlement for {invoice.vendor_name or 'Invoice'}"
        )

        # Save to database
        db_split = Split(
            invoice_id=invoice.id,
            participant_email=participant.participant_email,
            original_amount=original_share,
            target_currency=payload.target_currency.upper(),
            fx_rate_used=fx_rate,
            converted_amount=converted_share,
            paypal_status="CREATED"
        )
        db.add(db_split)

        splits_summary.append({
            "participant": participant.participant_email,
            "original_amount": original_share,
            "original_currency": invoice.currency,
            "fx_rate_used": fx_rate,
            "converted_amount": converted_share,
            "target_currency": payload.target_currency.upper(),
            "paypal_order_id": order_id,
            "paypal_approve_url": approve_link
        })

    db.commit()

    return {
        "invoice_id": invoice.id,
        "total_original": total_amount,
        "currency": invoice.currency,
        "target_currency": payload.target_currency.upper(),
        "fx_rate_applied": fx_rate,
        "splits": splits_summary
    }


# --- 5. Reconciliation CSV Export ---
@app.get("/api/invoices/export", tags=["Reconciliation"])
def export_invoices(
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    currency: Optional[str] = Query(None),
    flagged_only: bool = Query(False),
    db: Session = Depends(get_db)
):
    """Generates and streams a CSV report for reconciliation and accounting."""
    query = db.query(Invoice)

    if start_date:
        query = query.filter(Invoice.invoice_date >= start_date)
    if end_date:
        query = query.filter(Invoice.invoice_date <= end_date)
    if currency:
        query = query.filter(Invoice.currency == currency.upper())
    if flagged_only:
        query = query.join(Invoice.audit_flags)

    invoices = query.all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Invoice ID",
        "Vendor Name",
        "Invoice Date",
        "Currency",
        "Subtotal",
        "Tax",
        "Total",
        "Flag Count",
        "Audit Flags",
        "Created At"
    ])

    for inv in invoices:
        flag_types = "; ".join([f"{f.flag_type} ({f.severity})" for f in inv.audit_flags])
        writer.writerow([
            inv.id,
            inv.vendor_name or "Unknown",
            str(inv.invoice_date or ""),
            inv.currency,
            f"{float(inv.subtotal):.2f}",
            f"{float(inv.tax):.2f}",
            f"{float(inv.total):.2f}",
            len(inv.audit_flags),
            flag_types,
            inv.created_at.isoformat()
        ])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=paysplit_reconciliation_report.csv"}
    )
