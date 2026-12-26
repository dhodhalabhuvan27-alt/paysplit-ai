# PaySplit AI v2 — Multi-Currency Invoice & Expense Auditor

[![Live Demo on Netlify](https://img.shields.io/badge/Live%20Demo-Netlify-00C7B7?logo=netlify&logoColor=white)](https://agent-6aedb94152c0bac0f41621f2--paysplit-ai.netlify.app/)
[![CI / DevSecOps Pipeline](https://github.com/dhodhalabhuvan27-alt/paysplit-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/dhodhalabhuvan27-alt/paysplit-ai/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)](https://fastapi.tiangolo.com)
[![Docker Ready](https://img.shields.io/badge/Docker-Ready-2496ED.svg)](https://www.docker.com/)

PaySplit AI v2 upgrades bill-splitting from a simple prototype into a production-ready FinTech expense auditor and settlement engine. It reconciles multi-currency invoices across **INR, MUR, and USD**, automatically flagging arithmetic discrepancies, duplicate bills, and hidden foreign-exchange (FX) markups prior to executing PayPal split settlements.

---

## 🌐 Live Public Demo

* **Netlify Live View**: [https://agent-6aedb94152c0bac0f41621f2--paysplit-ai.netlify.app/](https://agent-6aedb94152c0bac0f41621f2--paysplit-ai.netlify.app/)

> **Note:** The Netlify link hosts the public web interface preview of PaySplit AI. The v2 FastAPI + PostgreSQL Audit API is containerized with `Dockerfile` and `render.yaml` for backend deployment on Render.

---

## 🏛 System Architecture

```mermaid
flowchart TD
    User["User / Client"] -->|Uploads PDF / Image| API["FastAPI Entrypoint (/api/invoices/upload)"]
    API --> Extractor["Structured Extractor (Gemini / Pydantic)"]
    Extractor --> Hash["SHA-256 Content Hasher"]
    Hash --> Auditor["Audit & Multi-Currency Engine"]
    
    subgraph "Deterministic & Anomaly Engine"
        Auditor --> MathCheck["Math Verification (quantity * price + tax)"]
        Auditor --> SQLDup["SQL Duplicate Detector (Hash & 3-Day Window)"]
        Auditor --> FXEngine["MCP FX Service (Live INR / MUR / USD Rates)"]
    end
    
    Auditor --> Flags["Generate audit_flags (HIGH / MED / LOW)"]
    Auditor --> DB[("PostgreSQL Database (Render)")]
    
    User -->|Inspects Warnings| Review["GET /api/invoices/{id}/audit"]
    User -->|Triggers Split| SplitAPI["POST /api/invoices/{id}/split"]
    SplitAPI --> FXCalc["Multi-Currency Converter"]
    FXCalc --> PayPal["PayPal Orders v2 API (Sandbox Settlement)"]
    
    User -->|Downloads Report| Export["GET /api/invoices/export (CSV Stream)"]
```

---

## 🚀 Key Features

* **Deterministic + LLM Anomaly Detection**:
  * **Line-Item Arithmetic**: Verifies $\sum (\text{quantity} \times \text{unit\_price}) + \text{tax} = \text{stated\_total}$ within a 0.01 tolerance (`MATH_MISMATCH`).
  * **SQL Duplicate Detection**: Flags exact binary duplicates via SHA-256 hash collision and near-duplicates (same vendor and total within a ±3-day window) (`DUPLICATE_BILL`).
  * **Hidden FX Markup Detection**: Cross-references merchant conversion rates against real-time mid-market rates for INR, MUR, and USD (`FX_MARKUP_HIGH`).
  * **Metadata Validation**: Flags missing vendor names, invoice dates, or itemized breakdowns (`MISSING_FIELD`).
* **Custom Model Context Protocol (MCP) Server**: Exposes `get_live_fx_rate`, `check_duplicates`, and `verify_invoice_math` as standardized MCP tools (`mcp_server/fx_audit_server.py`).
* **PayPal Orders v2 Settlement**: Automates sandbox checkout order creation for each participant in their desired target currency.
* **Reconciliation CSV Streaming**: Instant export of audited expenses for accounting, business reimbursement, or tax filing.
* **DevSecOps & Automated Guardrails**: GitHub Actions CI with `pytest`, `ruff` linting, and `gitleaks` secret scanning.

---

## 🔌 REST API Endpoints

| Method & Path | Purpose |
| :--- | :--- |
| `POST /api/invoices/upload` | Extracts structured line items, persists to DB, and runs the full audit pipeline. |
| `GET /api/invoices/{id}/audit` | Returns invoice details, line items, INR/MUR/USD FX breakdown, and all `audit_flags`. |
| `POST /api/invoices/{id}/split` | Converts splits using live FX rates and triggers PayPal Sandbox order creation. |
| `GET /api/invoices/export` | Streams a reconciliation CSV report (`start_date`, `end_date`, `currency`, `flagged_only`). |
| `GET /health` | Health-check endpoint (`{"status": "ok", "db": "connected"}`) for zero-downtime deploys. |

---

## 📂 Repository Structure

```
paysplit-ai/
├── app/
│   ├── __init__.py
│   ├── main.py             # FastAPI entrypoint, routes, CORS & middleware
│   ├── extractor.py        # PDF/image receipt parser returning strict Pydantic InvoiceData
│   ├── auditor.py          # Deterministic + anomaly audit engine
│   ├── models.py           # SQLAlchemy ORM models (invoices, line_items, audit_flags, splits)
│   ├── database.py         # PostgreSQL connection pooling & session dependency
│   └── paypal_client.py    # PayPal OAuth2 & split-request client (reads exclusively from env)
├── mcp_server/
│   ├── __init__.py
│   └── fx_audit_server.py  # Custom MCP tool server exposing FX and audit tools
├── evals/
│   ├── test_receipts.py    # Pytest evaluation suite for anomaly recall & precision
│   ├── generate_corpus.py  # Benchmark corpus generator
│   └── sample_invoices/    # 10 multi-currency test receipts (INR, MUR, USD)
├── tests/
│   ├── test_api.py         # REST API endpoint unit & integration tests
│   └── test_auditor.py     # Core auditor logic & verification tests
├── .github/
│   └── workflows/
│       └── ci.yml          # GitHub Actions CI (pytest, ruff, gitleaks)
├── Dockerfile              # Multi-stage container with dynamic $PORT binding
├── render.yaml             # Render infrastructure-as-code specification
├── requirements.txt        # Python dependencies
├── pyproject.toml          # Ruff configuration
├── pytest.ini              # Pytest configuration
├── .env.example            # Environment variable template
├── .gitignore              # Strict secret & build exclusion rules
├── LICENSE                 # MIT License
└── README.md
```

---

## 🗄 PostgreSQL Database Schema

| Table | Key Columns | Description |
| :--- | :--- | :--- |
| `invoices` | `id` (UUID PK), `vendor_name`, `invoice_date`, `currency`, `subtotal`, `tax`, `total`, `content_hash` (Unique), `created_at` | Primary record of every uploaded bill/receipt. |
| `line_items` | `id` (UUID PK), `invoice_id` (FK), `description`, `quantity`, `unit_price`, `line_total` | Granular per-item extracted charges for itemized bill splitting. |
| `audit_flags` | `id` (UUID PK), `invoice_id` (FK), `flag_type` (ENUM), `severity` (ENUM), `details`, `resolved` | Tracks detected anomalies (`MATH_MISMATCH`, `DUPLICATE_BILL`, `FX_MARKUP_HIGH`, `MISSING_FIELD`). |
| `splits` | `id` (UUID PK), `invoice_id` (FK), `participant_email`, `original_amount`, `target_currency`, `fx_rate_used`, `converted_amount`, `paypal_status` | Multi-currency split calculations and PayPal settlement orders. |

---

## 🛠 Local Setup & Installation

### 1. Clone & Configure Environment
```bash
git clone https://github.com/dhodhalabhuvan27-alt/paysplit-ai.git
cd paysplit-ai
cp .env.example .env
```
Edit `.env` to supply your credentials (leave `DATABASE_URL` empty or set `sqlite:///./paysplit.db` for local SQLite testing):
```ini
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/paysplit_db
GEMINI_API_KEY=your_gemini_api_key_here
PAYPAL_CLIENT_ID=your_paypal_sandbox_client_id
PAYPAL_CLIENT_SECRET=your_paypal_sandbox_client_secret
PAYPAL_BASE_URL=https://api-m.sandbox.paypal.com
```

### 2. Install Dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Run Locally
```bash
uvicorn app.main:app --reload --port 8000
```
Interactive Swagger API documentation will be available at: `http://localhost:8000/docs`.

---

## 🧪 Running the Test & Benchmark Suite

Execute unit tests and evaluation benchmarks:
```bash
pytest -v tests/ evals/
```

Run linting:
```bash
ruff check app mcp_server tests evals
```

### Benchmark Results
* **Automated Suite**: 13/13 tests passing (`tests/test_api.py`, `tests/test_auditor.py`, `evals/test_receipts.py`).
* **Anomaly Detection**: 100% precision and 100% recall across the 10-invoice synthetic benchmark corpus covering clean bills, math errors, near-duplicates, missing fields, and high FX markups across INR, MUR, and USD.
* **Linting**: `ruff check app mcp_server tests evals` passes with 0 errors.

---

## 🐳 Docker & Cloud Deployment (Render)

Build and run locally with Docker:
```bash
docker build -t paysplit-ai-v2 .
docker run -p 8000:8000 --env-file .env paysplit-ai-v2
```

### Deploy Backend to Render
The repository includes `render.yaml` for zero-downtime deployment:
1. Connect this repository on the **Render Dashboard**.
2. Select **Blueprint** deployment.
3. Render automatically provisions a managed PostgreSQL instance and deploys the web service with `/health` check validation.

---

## 🔒 Security & Credential Hygiene

* **Zero Hardcoded Secrets**: All PayPal and Gemini keys are loaded strictly from environment variables (`.env` is gitignored; `.env.example` provides placeholders).
* **Automated CI Scanning**: `gitleaks` runs on every push and pull request to enforce credential hygiene before merging.
* **Content Hash Deduplication**: SHA-256 hashing prevents duplicate bill submissions.

---

## 📄 License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.
