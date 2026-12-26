import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app

# Setup test in-memory SQLite database using StaticPool so all connections share the tables
SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    try:
        db = TestingSessionLocal()
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db

client = TestClient(app)


@pytest.fixture(autouse=True)
def run_around_tests():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["db"] == "connected"


def test_invoice_upload_and_audit():
    sample_invoice = {
        "vendor_name": "Acme Supermarket",
        "invoice_date": "2026-11-18",
        "currency": "USD",
        "subtotal": 50.0,
        "tax": 5.0,
        "total": 55.0,
        "line_items": [
            {"description": "Product A", "quantity": 2.0, "unit_price": 25.0, "line_total": 50.0}
        ]
    }
    file_bytes = json.dumps(sample_invoice).encode("utf-8")

    response = client.post(
        "/api/invoices/upload",
        files={"file": ("invoice.json", file_bytes, "application/json")},
        data={"target_currency": "USD"}
    )

    assert response.status_code == 200
    res_data = response.json()
    assert "invoice_id" in res_data
    assert res_data["extracted_data"]["vendor_name"] == "Acme Supermarket"
    assert res_data["extracted_data"]["total"] == 55.0

    invoice_id = res_data["invoice_id"]

    # Test audit review endpoint
    audit_res = client.get(f"/api/invoices/{invoice_id}/audit")
    assert audit_res.status_code == 200
    audit_data = audit_res.json()
    assert audit_data["invoice_id"] == invoice_id
    assert "fx_rates" in audit_data


def test_invoice_split_endpoint():
    # First upload an invoice
    sample_invoice = {
        "vendor_name": "Team Dinner",
        "invoice_date": "2026-11-18",
        "currency": "USD",
        "subtotal": 90.0,
        "tax": 10.0,
        "total": 100.0,
        "line_items": [
            {"description": "Dinner Set", "quantity": 1.0, "unit_price": 90.0, "line_total": 90.0}
        ]
    }
    file_bytes = json.dumps(sample_invoice).encode("utf-8")
    upload_res = client.post(
        "/api/invoices/upload",
        files={"file": ("dinner.json", file_bytes, "application/json")}
    )
    invoice_id = upload_res.json()["invoice_id"]

    # Split between 2 participants into INR
    split_payload = {
        "participants": [
            {"participant_email": "alice@example.com"},
            {"participant_email": "bob@example.com"}
        ],
        "target_currency": "INR"
    }

    split_res = client.post(f"/api/invoices/{invoice_id}/split", json=split_payload)
    assert split_res.status_code == 200
    split_data = split_res.json()
    assert split_data["target_currency"] == "INR"
    assert len(split_data["splits"]) == 2
    assert split_data["splits"][0]["original_amount"] == 50.0
    assert split_data["splits"][0]["converted_amount"] > 0
    assert "paypal_order_id" in split_data["splits"][0]


def test_reconciliation_csv_export():
    # Upload an invoice to ensure records exist
    sample_invoice = {
        "vendor_name": "Export Test Vendor",
        "invoice_date": "2026-11-18",
        "currency": "USD",
        "subtotal": 30.0,
        "tax": 3.0,
        "total": 33.0,
        "line_items": []
    }
    file_bytes = json.dumps(sample_invoice).encode("utf-8")
    client.post(
        "/api/invoices/upload",
        files={"file": ("export_test.json", file_bytes, "application/json")}
    )

    response = client.get("/api/invoices/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    csv_text = response.text
    assert "Invoice ID" in csv_text
    assert "Export Test Vendor" in csv_text
