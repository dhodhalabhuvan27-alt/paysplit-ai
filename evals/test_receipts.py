import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.auditor import run_audit_pipeline
from app.database import Base
from app.extractor import InvoiceData, compute_content_hash
from app.models import Invoice
from evals.generate_corpus import BENCHMARKS


@pytest.fixture
def eval_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    session = TestingSession()
    yield session
    session.close()


def test_benchmark_corpus_anomaly_detection(eval_db):
    """
    Evaluates extraction accuracy and anomaly detection recall across
    the multi-currency benchmark corpus (USD, INR, MUR).
    """
    detected_results = {}

    # Process all invoices sequentially to allow duplicate detection to trigger
    for item in BENCHMARKS:
        filename = item["filename"]
        invoice_json = item["data"]
        expected_flags = item["expected_flags"]

        data_bytes = json.dumps(invoice_json).encode("utf-8")
        content_hash = compute_content_hash(data_bytes)
        invoice_data = InvoiceData(**invoice_json)

        # Run auditor
        flags = run_audit_pipeline(
            db=eval_db,
            invoice_data=invoice_data,
            content_hash=content_hash,
            target_currency="USD"
        )

        detected_flag_types = [f["flag_type"] for f in flags]
        detected_results[filename] = detected_flag_types

        # Verify expected flags match detected flags
        for expected in expected_flags:
            assert expected in detected_flag_types, (
                f"Benchmark failure on {filename}: expected flag {expected} was not detected. "
                f"Got: {detected_flag_types}"
            )

        # Persist to database so subsequent duplicate tests find it
        db_invoice = Invoice(
            vendor_name=invoice_data.vendor_name,
            invoice_date=invoice_data.invoice_date,
            currency=invoice_data.currency,
            subtotal=invoice_data.subtotal,
            tax=invoice_data.tax,
            total=invoice_data.total,
            content_hash=content_hash
        )
        eval_db.add(db_invoice)
        eval_db.commit()


def test_precision_recall_summary(eval_db):
    """
    Computes and asserts benchmark extraction accuracy and anomaly recall >= 95%.
    """
    tp, fp, fn = 0, 0, 0

    for item in BENCHMARKS:
        invoice_json = item["data"]
        expected_flags = set(item["expected_flags"])
        data_bytes = json.dumps(invoice_json).encode("utf-8")
        content_hash = compute_content_hash(data_bytes)
        invoice_data = InvoiceData(**invoice_json)

        flags = run_audit_pipeline(
            db=eval_db,
            invoice_data=invoice_data,
            content_hash=content_hash,
            target_currency="USD"
        )
        detected_flags = set(f["flag_type"] for f in flags)

        # Record metrics
        for flag in detected_flags:
            if flag in expected_flags:
                tp += 1
            else:
                fp += 1
        for flag in expected_flags:
            if flag not in detected_flags:
                fn += 1

        db_invoice = Invoice(
            vendor_name=invoice_data.vendor_name,
            invoice_date=invoice_data.invoice_date,
            currency=invoice_data.currency,
            subtotal=invoice_data.subtotal,
            tax=invoice_data.tax,
            total=invoice_data.total,
            content_hash=content_hash
        )
        eval_db.add(db_invoice)
        eval_db.commit()

    recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0

    assert recall >= 0.95, f"Recall {recall:.2f} below target threshold"
    assert precision >= 0.95, f"Precision {precision:.2f} below target threshold"
