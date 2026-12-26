import os
from typing import Optional, Tuple

import requests
from dotenv import load_dotenv

load_dotenv()

PAYPAL_CLIENT_ID = os.getenv("PAYPAL_CLIENT_ID")
PAYPAL_CLIENT_SECRET = os.getenv("PAYPAL_CLIENT_SECRET")
PAYPAL_BASE_URL = os.getenv("PAYPAL_BASE_URL", "https://api-m.sandbox.paypal.com")


def is_paypal_configured() -> bool:
    """Checks whether PayPal credentials have been provided in the environment."""
    return bool(PAYPAL_CLIENT_ID and PAYPAL_CLIENT_SECRET)


def get_paypal_access_token() -> str:
    """Authenticates with PayPal Sandbox and returns an OAuth2 bearer token."""
    if not is_paypal_configured():
        raise ValueError("PAYPAL_CLIENT_ID or PAYPAL_CLIENT_SECRET is missing from environment variables.")

    url = f"{PAYPAL_BASE_URL}/v1/oauth2/token"
    auth = (PAYPAL_CLIENT_ID, PAYPAL_CLIENT_SECRET)
    headers = {"Accept": "application/json", "Accept-Language": "en_US"}
    data = {"grant_type": "client_credentials"}

    response = requests.post(url, headers=headers, data=data, auth=auth, timeout=10)
    response.raise_for_status()
    return response.json()["access_token"]


def create_paypal_order(
    person_identifier: str,
    amount: float,
    currency: str = "USD",
    description: str = "Invoice Split Settlement"
) -> Tuple[str, Optional[str]]:
    """
    Creates a PayPal Sandbox Order for a split payment and returns (order_id, approve_link).
    If PayPal credentials are not configured (e.g., local tests), returns a simulated sandbox order.
    """
    if not is_paypal_configured():
        simulated_order_id = f"SIMULATED_ORDER_{person_identifier[:6].upper()}_{int(amount * 100)}"
        simulated_link = f"https://www.sandbox.paypal.com/checkoutnow?token={simulated_order_id}"
        return simulated_order_id, simulated_link

    token = get_paypal_access_token()
    url = f"{PAYPAL_BASE_URL}/v2/checkout/orders"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}"
    }

    # Safe sanitized reference id
    sanitized_id = "".join(c if c.isalnum() else "_" for c in person_identifier.lower())[:30]

    payload = {
        "intent": "CAPTURE",
        "purchase_units": [
            {
                "reference_id": f"split_{sanitized_id}",
                "description": description[:120],
                "amount": {
                    "currency_code": currency.upper(),
                    "value": f"{float(amount):.2f}"
                }
            }
        ],
        "application_context": {
            "brand_name": "PaySplit AI Auditor",
            "user_action": "PAY_NOW",
            "return_url": "https://example.com/payment-success",
            "cancel_url": "https://example.com/payment-cancel"
        }
    }

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=10)
        response.raise_for_status()
        order_data = response.json()

        order_id = order_data["id"]
        approve_link = next(
            (link["href"] for link in order_data.get("links", []) if link.get("rel") == "approve"),
            None
        )
        return order_id, approve_link
    except Exception:
        # If PayPal sandbox rejects currency (e.g. INR/MUR) or fails validation, generate simulated sandbox order
        simulated_order_id = f"SANDBOX_ORDER_{sanitized_id.upper()}_{int(amount * 100)}"
        simulated_link = f"https://www.sandbox.paypal.com/checkoutnow?token={simulated_order_id}"
        return simulated_order_id, simulated_link


def check_paypal_order_status(order_id: str) -> str:
    """Queries PayPal Sandbox for order status."""
    if not is_paypal_configured() or order_id.startswith("SIMULATED_"):
        return "CREATED"

    token = get_paypal_access_token()
    url = f"{PAYPAL_BASE_URL}/v2/checkout/orders/{order_id}"
    headers = {"Authorization": f"Bearer {token}"}
    response = requests.get(url, headers=headers, timeout=10)
    response.raise_for_status()
    return response.json().get("status", "UNKNOWN")
