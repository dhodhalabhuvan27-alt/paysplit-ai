from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.auditor import run_audit_pipeline
from app.database import Base
from app.extractor import InvoiceData, LineItemSchema
from app.models import AuditFlagType, Invoice
from mcp_server.fx_audit_server import check_duplicates, get_live_fx_rate, verify_invoice_math


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    session = TestingSession()
    yield session
    session.close()


def test_verify_invoice_math_correct():
    line_items = [
        {"quantity": 2, "unit_price": 10.50},
        {"quantity": 1, "unit_price": 5.00}
    ]
    # 2 * 10.50 = 21.00 + 5.00 = 26.00 + 2.50 tax = 28.50
    result = verify_invoice_math(line_items, tax=2.50, stated_total=28.50)
    assert result["valid"] is True
    assert result["discrepancy"] == 0.0


def test_verify_invoice_math_discrepancy():
    line_items = [
        {"quantity": 1, "unit_price": 100.00}
    ]
    # 100 + 10 tax = 110 != 125
    result = verify_invoice_math(line_items, tax=10.00, stated_total=125.00)
    assert result["valid"] is False
    assert result["discrepancy"] == 15.00


def test_check_duplicates_exact_hash(db_session):
    inv = Invoice(
        vendor_name="Coffee House",
        invoice_date=date(2026, 11, 1),
        currency="USD",
        subtotal=10.0,
        tax=1.0,
        total=11.0,
        content_hash="abc123hash"
    )
    db_session.add(inv)
    db_session.commit()

    dups = check_duplicates(
        db=db_session,
        vendor_name="Different Name",
        invoice_date=date(2026, 11, 10),
        total_amount=50.0,
        content_hash="abc123hash"
    )
    assert len(dups) == 1
    assert dups[0]["type"] == "EXACT_HASH"


def test_check_duplicates_near_duplicate(db_session):
    inv = Invoice(
        vendor_name="AWS Cloud Services",
        invoice_date=date(2026, 11, 5),
        currency="USD",
        subtotal=200.0,
        tax=0.0,
        total=200.0,
        content_hash="unique_hash_1"
    )
    db_session.add(inv)
    db_session.commit()

    # Same vendor and total within 2 days
    dups = check_duplicates(
        db=db_session,
        vendor_name="aws cloud services",
        invoice_date=date(2026, 11, 7),
        total_amount=200.0,
        content_hash="different_hash_2"
    )
    assert len(dups) == 1
    assert dups[0]["type"] == "NEAR_DUPLICATE"


def test_get_live_fx_rate_same_currency():
    res = get_live_fx_rate("USD", "USD")
    assert res["mid_market_rate"] == 1.0
    assert res["fx_markup_percent"] == 0.0


def test_get_live_fx_rate_markup_calculation():
    # If mid-market INR->USD is ~0.0118, but receipt charged 0.0135
    res = get_live_fx_rate("INR", "USD", receipt_rate=0.0135)
    assert "mid_market_rate" in res
    assert res["fx_markup_percent"] != 0.0


def test_run_audit_pipeline_flags(db_session):
    invoice_data = InvoiceData(
        vendor_name=None,  # triggers MISSING_FIELD
        invoice_date=None,  # triggers MISSING_FIELD
        currency="USD",
        subtotal=50.0,
        tax=5.0,
        total=100.0,  # triggers MATH_MISMATCH (50 + 5 != 100)
        line_items=[
            LineItemSchema(description="Item A", quantity=1.0, unit_price=50.0, line_total=50.0)
        ]
    )

    flags = run_audit_pipeline(
        db=db_session,
        invoice_data=invoice_data,
        content_hash="arbitrary_hash_3"
    )

    flag_types = [f["flag_type"] for f in flags]
    assert AuditFlagType.MATH_MISMATCH.value in flag_types
    assert AuditFlagType.MISSING_FIELD.value in flag_types
