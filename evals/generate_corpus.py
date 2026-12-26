import json
import os

SAMPLE_DIR = os.path.dirname(__file__)

BENCHMARKS = [
    {
        "filename": "01_usd_clean_retail.json",
        "data": {
            "vendor_name": "Target Store 1042",
            "invoice_date": "2026-11-10",
            "currency": "USD",
            "subtotal": 54.00,
            "tax": 4.50,
            "total": 58.50,
            "line_items": [
                {"description": "Organic Milk 1 Gal", "quantity": 2.0, "unit_price": 4.50, "line_total": 9.00},
                {"description": "Whole Wheat Bread", "quantity": 3.0, "unit_price": 3.00, "line_total": 9.00},
                {"description": "Wireless Mouse", "quantity": 1.0, "unit_price": 36.00, "line_total": 36.00}
            ],
            "detected_fx_rate": None
        },
        "expected_flags": []
    },
    {
        "filename": "02_usd_math_error.json",
        "data": {
            "vendor_name": "Blue Cafe Bistro",
            "invoice_date": "2026-11-12",
            "currency": "USD",
            "subtotal": 40.00,
            "tax": 5.00,
            "total": 60.00,  # Math mismatch: 40 + 5 = 45 != 60
            "line_items": [
                {"description": "Avocado Toast", "quantity": 2.0, "unit_price": 12.00, "line_total": 24.00},
                {"description": "Cold Brew Coffee", "quantity": 2.0, "unit_price": 8.00, "line_total": 16.00}
            ],
            "detected_fx_rate": None
        },
        "expected_flags": ["MATH_MISMATCH"]
    },
    {
        "filename": "03_inr_clean_consulting.json",
        "data": {
            "vendor_name": "Infosys Software Consulting",
            "invoice_date": "2026-11-15",
            "currency": "INR",
            "subtotal": 10000.00,
            "tax": 1800.00,
            "total": 11800.00,
            "line_items": [
                {"description": "Backend Cloud Integration Hours", "quantity": 10.0, "unit_price": 1000.00, "line_total": 10000.00}
            ],
            "detected_fx_rate": None
        },
        "expected_flags": []
    },
    {
        "filename": "04_mur_resort_hotel.json",
        "data": {
            "vendor_name": "Grand Baie Hotel Mauritius",
            "invoice_date": "2026-11-05",
            "currency": "MUR",
            "subtotal": 8500.00,
            "tax": 1275.00,
            "total": 9775.00,
            "line_items": [
                {"description": "Ocean Suite Night", "quantity": 1.0, "unit_price": 8500.00, "line_total": 8500.00}
            ],
            "detected_fx_rate": None
        },
        "expected_flags": []
    },
    {
        "filename": "05_inr_duplicate_base.json",
        "data": {
            "vendor_name": "Airtel Broadband Office",
            "invoice_date": "2026-11-01",
            "currency": "INR",
            "subtotal": 1499.00,
            "tax": 269.82,
            "total": 1768.82,
            "line_items": [
                {"description": "Fibre Gigabit 1 Month", "quantity": 1.0, "unit_price": 1499.00, "line_total": 1499.00}
            ],
            "detected_fx_rate": None
        },
        "expected_flags": []
    },
    {
        "filename": "06_inr_duplicate_near.json",
        "data": {
            "vendor_name": "Airtel Broadband Office",
            "invoice_date": "2026-11-02",  # Within 1 day! Same vendor, same total
            "currency": "INR",
            "subtotal": 1499.00,
            "tax": 269.82,
            "total": 1768.82,
            "line_items": [
                {"description": "Fibre Gigabit 1 Month", "quantity": 1.0, "unit_price": 1499.00, "line_total": 1499.00}
            ],
            "detected_fx_rate": None
        },
        "expected_flags": ["DUPLICATE_BILL"]
    },
    {
        "filename": "07_mur_hidden_fx_markup.json",
        "data": {
            "vendor_name": "Port Louis Duty Free",
            "invoice_date": "2026-11-14",
            "currency": "MUR",
            "subtotal": 4620.00,
            "tax": 0.00,
            "total": 4620.00,
            "line_items": [
                {"description": "Mauritian Vanilla & Tea Set", "quantity": 2.0, "unit_price": 2310.00, "line_total": 4620.00}
            ],
            "detected_fx_rate": 0.0260  # ~20% markup over typical mid-market ~0.0216 MUR->USD
        },
        "expected_flags": ["FX_MARKUP_HIGH"]
    },
    {
        "filename": "08_missing_vendor_and_date.json",
        "data": {
            "vendor_name": None,
            "invoice_date": None,
            "currency": "USD",
            "subtotal": 25.00,
            "tax": 2.50,
            "total": 27.50,
            "line_items": [
                {"description": "Generic Taxi Trip", "quantity": 1.0, "unit_price": 25.00, "line_total": 25.00}
            ],
            "detected_fx_rate": None
        },
        "expected_flags": ["MISSING_FIELD"]
    },
    {
        "filename": "09_usd_large_team_dinner.json",
        "data": {
            "vendor_name": "Steakhouse 88",
            "invoice_date": "2026-11-16",
            "currency": "USD",
            "subtotal": 450.00,
            "tax": 45.00,
            "total": 495.00,
            "line_items": [
                {"description": "Ribeye Steaks", "quantity": 5.0, "unit_price": 70.00, "line_total": 350.00},
                {"description": "Beverages", "quantity": 10.0, "unit_price": 10.00, "line_total": 100.00}
            ],
            "detected_fx_rate": None
        },
        "expected_flags": []
    },
    {
        "filename": "10_inr_subtotal_math_error.json",
        "data": {
            "vendor_name": "Swiggy Cloud Kitchen",
            "invoice_date": "2026-11-17",
            "currency": "INR",
            "subtotal": 800.00,
            "tax": 40.00,
            "total": 990.00,  # 800 + 40 = 840 != 990
            "line_items": [
                {"description": "Paneer Biryani", "quantity": 2.0, "unit_price": 400.00, "line_total": 800.00}
            ],
            "detected_fx_rate": None
        },
        "expected_flags": ["MATH_MISMATCH"]
    }
]


def populate_sample_invoices():
    target_dir = os.path.join(SAMPLE_DIR, "sample_invoices")
    os.makedirs(target_dir, exist_ok=True)
    for b in BENCHMARKS:
        path = os.path.join(target_dir, b["filename"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(b["data"], f, indent=2)
    print(f"Successfully generated {len(BENCHMARKS)} benchmark invoices in {target_dir}")


if __name__ == "__main__":
    populate_sample_invoices()
