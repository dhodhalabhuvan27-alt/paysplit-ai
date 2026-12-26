import time
from datetime import timedelta
from typing import Any, Dict, List, Optional

import requests
from sqlalchemy.orm import Session

from app.models import Invoice

# In-memory cache for live exchange rates: {base_currency: (timestamp, rates_dict)}
_FX_CACHE: Dict[str, tuple[float, Dict[str, float]]] = {}
CACHE_TTL_SECONDS = 3600  # 1 hour

# Fallback baseline rates relative to USD if network is offline
FALLBACK_USD_RATES = {
    "USD": 1.0,
    "INR": 84.50,
    "MUR": 46.20,
    "EUR": 0.92,
    "GBP": 0.79
}


def get_live_fx_rate(
    base_currency: str,
    target_currency: str,
    receipt_rate: Optional[float] = None
) -> Dict[str, Any]:
    """
    Fetches real-time mid-market exchange rates (e.g., INR, MUR, USD) with 1-hour in-memory cache,
    and calculates FX markup percentage if a card/receipt rate is provided.
    """
    base_curr = base_currency.upper().strip()
    target_curr = target_currency.upper().strip()

    if base_curr == target_curr:
        return {
            "base_currency": base_curr,
            "target_currency": target_curr,
            "mid_market_rate": 1.0,
            "receipt_rate": receipt_rate,
            "fx_markup_percent": 0.0,
            "cached": True
        }

    now = time.time()
    rates: Optional[Dict[str, float]] = None

    # Check cache
    if base_curr in _FX_CACHE:
        cached_time, cached_rates = _FX_CACHE[base_curr]
        if now - cached_time < CACHE_TTL_SECONDS:
            rates = cached_rates

    # Fetch live rates if not in cache
    if rates is None:
        try:
            url = f"https://open.er-api.com/v6/latest/{base_curr}"
            res = requests.get(url, timeout=5)
            if res.status_code == 200:
                data = res.json()
                if data.get("result") == "success" and "rates" in data:
                    rates = data["rates"]
                    _FX_CACHE[base_curr] = (now, rates)
        except Exception:
            pass

    # Fallback to hardcoded baseline conversion if API is unreachable
    if not rates:
        base_to_usd = 1.0 / FALLBACK_USD_RATES.get(base_curr, 1.0)
        target_per_usd = FALLBACK_USD_RATES.get(target_curr, 1.0)
        rate = base_to_usd * target_per_usd
    else:
        rate = rates.get(target_curr, 1.0)

    markup_percent = 0.0
    if receipt_rate and rate > 0:
        markup_percent = round(((receipt_rate - rate) / rate) * 100, 2)

    return {
        "base_currency": base_curr,
        "target_currency": target_curr,
        "mid_market_rate": round(rate, 6),
        "receipt_rate": receipt_rate,
        "fx_markup_percent": markup_percent,
        "cached": (base_curr in _FX_CACHE)
    }


def check_duplicates(
    db: Session,
    vendor_name: Optional[str],
    invoice_date: Any,
    total_amount: float,
    content_hash: str,
    exclude_invoice_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    Queries database for exact content_hash matches or near-duplicates
    (same vendor and amount within a 3-day window).
    """
    duplicates = []

    # 1. Exact content_hash match check
    exact_match_query = db.query(Invoice).filter(Invoice.content_hash == content_hash)
    if exclude_invoice_id:
        exact_match_query = exact_match_query.filter(Invoice.id != exclude_invoice_id)
    exact_match = exact_match_query.first()

    if exact_match:
        duplicates.append({
            "type": "EXACT_HASH",
            "invoice_id": exact_match.id,
            "vendor_name": exact_match.vendor_name,
            "total": float(exact_match.total),
            "invoice_date": str(exact_match.invoice_date) if exact_match.invoice_date else None,
            "details": f"Exact binary duplicate found matching invoice {exact_match.id}"
        })
        return duplicates

    # 2. Near-duplicate match: same vendor and amount within +/- 3 days
    if vendor_name and invoice_date:
        start_date = invoice_date - timedelta(days=3)
        end_date = invoice_date + timedelta(days=3)

        near_matches_query = db.query(Invoice).filter(
            Invoice.vendor_name.ilike(vendor_name.strip()),
            Invoice.total == total_amount,
            Invoice.invoice_date >= start_date,
            Invoice.invoice_date <= end_date
        )
        if exclude_invoice_id:
            near_matches_query = near_matches_query.filter(Invoice.id != exclude_invoice_id)

        near_matches = near_matches_query.all()
        for match in near_matches:
            duplicates.append({
                "type": "NEAR_DUPLICATE",
                "invoice_id": match.id,
                "vendor_name": match.vendor_name,
                "total": float(match.total),
                "invoice_date": str(match.invoice_date) if match.invoice_date else None,
                "details": (
                    f"Near-duplicate: matching vendor '{vendor_name}' and amount {total_amount} "
                    f"dated {match.invoice_date} (within 3 days of {invoice_date})"
                )
            })

    return duplicates


def verify_invoice_math(
    line_items: List[Dict[str, Any]],
    tax: float,
    stated_total: float,
    tolerance: float = 0.01
) -> Dict[str, Any]:
    """
    Deterministically verifies that the sum of quantity * unit_price plus tax
    matches stated_total within 0.01 tolerance, returning exact discrepancy details.
    """
    calculated_subtotal = 0.0
    for item in line_items:
        qty = float(item.get("quantity", 1.0))
        unit = float(item.get("unit_price", 0.0))
        calculated_subtotal += (qty * unit)

    calculated_total = round(calculated_subtotal + float(tax), 2)
    stated_total = round(float(stated_total), 2)
    discrepancy = round(abs(calculated_total - stated_total), 2)

    is_valid = discrepancy <= tolerance

    return {
        "valid": is_valid,
        "calculated_subtotal": round(calculated_subtotal, 2),
        "tax": float(tax),
        "calculated_total": calculated_total,
        "stated_total": stated_total,
        "discrepancy": discrepancy,
        "tolerance": tolerance,
        "details": (
            f"Calculated sum ({calculated_subtotal:.2f} + {tax:.2f} = {calculated_total:.2f}) "
            f"{'matches' if is_valid else 'does not match'} stated total {stated_total:.2f} (diff: {discrepancy:.2f})"
        )
    }


if __name__ == "__main__":
    # MCP Standard CLI server runner
    import json
    import sys

    print("PaySplit AI MCP FX & Audit Server initialized on stdio", file=sys.stderr)
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
            method = req.get("method")
            params = req.get("params", {})
            req_id = req.get("id")

            if method == "tools/list":
                tools = [
                    {
                        "name": "get_live_fx_rate",
                        "description": "Fetch real-time mid-market exchange rate and compute markup",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "base_currency": {"type": "string"},
                                "target_currency": {"type": "string"},
                                "receipt_rate": {"type": "number"}
                            },
                            "required": ["base_currency", "target_currency"]
                        }
                    },
                    {
                        "name": "verify_invoice_math",
                        "description": "Deterministically verify line item calculations against stated total",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "line_items": {"type": "array"},
                                "tax": {"type": "number"},
                                "stated_total": {"type": "number"}
                            },
                            "required": ["line_items", "tax", "stated_total"]
                        }
                    }
                ]
                sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}) + "\n")
                sys.stdout.flush()
            elif method == "tools/call":
                name = params.get("name")
                args = params.get("arguments", {})
                if name == "get_live_fx_rate":
                    res = get_live_fx_rate(args.get("base_currency"), args.get("target_currency"), args.get("receipt_rate"))
                elif name == "verify_invoice_math":
                    res = verify_invoice_math(args.get("line_items", []), args.get("tax", 0.0), args.get("stated_total", 0.0))
                else:
                    res = {"error": f"Unknown tool: {name}"}
                sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps(res)}]}}) + "\n")
                sys.stdout.flush()
        except Exception as e:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "error": {"code": -32603, "message": str(e)}}) + "\n")
            sys.stdout.flush()
