from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.extractor import InvoiceData
from app.models import AuditFlagType, AuditSeverity
from mcp_server.fx_audit_server import check_duplicates, get_live_fx_rate, verify_invoice_math


def run_audit_pipeline(
    db: Session,
    invoice_data: InvoiceData,
    content_hash: str,
    target_currency: Optional[str] = None,
    exclude_invoice_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    Executes the full deterministic + anomaly audit engine on an extracted invoice:
    1. Deterministic arithmetic check on line items and taxes.
    2. Exact hash and near-duplicate SQL lookups.
    3. Essential metadata completeness validation.
    4. Multi-currency foreign exchange markup verification.
    """
    flags: List[Dict[str, Any]] = []

    # 1. Deterministic Math Check
    line_items_dict = [item.model_dump() for item in invoice_data.line_items]
    math_result = verify_invoice_math(
        line_items=line_items_dict,
        tax=invoice_data.tax,
        stated_total=invoice_data.total
    )

    if not math_result["valid"]:
        flags.append({
            "flag_type": AuditFlagType.MATH_MISMATCH.value,
            "severity": AuditSeverity.HIGH.value,
            "details": (
                f"Arithmetic discrepancy detected: computed total is {math_result['calculated_total']:.2f} "
                f"({math_result['calculated_subtotal']:.2f} subtotal + {math_result['tax']:.2f} tax), "
                f"but stated total is {math_result['stated_total']:.2f} (difference of {math_result['discrepancy']:.2f})."
            )
        })

    # 2. Duplicate Check
    duplicates = check_duplicates(
        db=db,
        vendor_name=invoice_data.vendor_name,
        invoice_date=invoice_data.invoice_date,
        total_amount=invoice_data.total,
        content_hash=content_hash,
        exclude_invoice_id=exclude_invoice_id
    )

    for dup in duplicates:
        flags.append({
            "flag_type": AuditFlagType.DUPLICATE_BILL.value,
            "severity": AuditSeverity.HIGH.value,
            "details": dup["details"]
        })

    # 3. Missing Essential Fields Check
    missing = []
    if not invoice_data.vendor_name:
        missing.append("vendor name")
    if not invoice_data.invoice_date:
        missing.append("invoice date")
    if not invoice_data.line_items:
        missing.append("itemized line items")

    if missing:
        flags.append({
            "flag_type": AuditFlagType.MISSING_FIELD.value,
            "severity": AuditSeverity.LOW.value if len(missing) == 1 else AuditSeverity.MEDIUM.value,
            "details": f"Incomplete invoice metadata: missing {', '.join(missing)}."
        })

    # 4. FX Markup Check
    if invoice_data.detected_fx_rate and target_currency:
        fx_data = get_live_fx_rate(
            base_currency=invoice_data.currency,
            target_currency=target_currency,
            receipt_rate=invoice_data.detected_fx_rate
        )
        markup = fx_data.get("fx_markup_percent", 0.0)
        if markup > 3.0:
            flags.append({
                "flag_type": AuditFlagType.FX_MARKUP_HIGH.value,
                "severity": AuditSeverity.MEDIUM.value,
                "details": (
                    f"Hidden FX markup detected: {markup:.2f}% markup over mid-market rate "
                    f"({fx_data['mid_market_rate']:.4f} vs receipt {invoice_data.detected_fx_rate:.4f})."
                )
            })

    return flags
