"""Razorpay Standard Checkout integration helpers."""
import hashlib
import hmac
import logging

import razorpay
import requests
from django.conf import settings
from razorpay.errors import BadRequestError, GatewayError, ServerError, SignatureVerificationError

logger = logging.getLogger(__name__)

MIN_ORDER_AMOUNT_PAISE = 100


class RazorpayAuthError(Exception):
    """Raised when Razorpay API credentials are missing or rejected (401)."""


class RazorpayAPIError(Exception):
    """Raised when the Razorpay API returns an upstream or network error (500)."""


def get_razorpay_credentials():
    """Return (key_id, key_secret) from Django settings / environment variables."""
    key_id = (getattr(settings, 'RAZORPAY_KEY_ID', '') or '').strip()
    key_secret = (getattr(settings, 'RAZORPAY_KEY_SECRET', '') or '').strip()
    return key_id, key_secret


def get_razorpay_client():
    """Return an authenticated Razorpay SDK client."""
    key_id, key_secret = get_razorpay_credentials()
    if not key_id or not key_secret:
        raise RazorpayAuthError("Razorpay API credentials are not configured.")
    return razorpay.Client(auth=(key_id, key_secret))


def create_razorpay_order(amount_paise, currency='INR', receipt=''):
    """Create a Razorpay order via POST https://api.razorpay.com/v1/orders."""
    if not isinstance(amount_paise, int) or amount_paise < MIN_ORDER_AMOUNT_PAISE:
        raise ValueError(f"Amount must be at least {MIN_ORDER_AMOUNT_PAISE} paise.")

    currency_clean = (currency or 'INR').strip().upper()
    payload = {
        'amount': amount_paise,
        'currency': currency_clean,
    }
    if receipt:
        payload['receipt'] = str(receipt)[:40]

    client = get_razorpay_client()
    try:
        rz_order = client.order.create(data=payload)
    except BadRequestError as exc:
        msg = str(exc) or 'Razorpay request failed.'
        lower = msg.lower()
        if 'auth' in lower or 'key' in lower or 'unauthorized' in lower:
            logger.warning("Razorpay authentication failure: %s", msg)
            raise RazorpayAuthError("Razorpay authentication failed.") from exc
        logger.error("Razorpay bad request error: %s", msg)
        raise RazorpayAPIError(msg) from exc
    except (GatewayError, ServerError, requests.exceptions.RequestException) as exc:
        logger.error("Razorpay API error while creating order: %s", exc)
        raise RazorpayAPIError("Failed to create Razorpay order. Please try again.") from exc
    except Exception as exc:
        logger.exception("Unexpected error creating Razorpay order")
        raise RazorpayAPIError("Unexpected error communicating with Razorpay.") from exc

    return {
        'order_id': rz_order['id'],
        'amount': rz_order['amount'],
        'currency': rz_order['currency'],
    }


def fetch_razorpay_order(order_id):
    """Fetch a Razorpay order by ID from Razorpay API."""
    client = get_razorpay_client()
    try:
        return client.order.fetch(order_id)
    except Exception as exc:
        logger.warning("Failed to fetch Razorpay order %s: %s", order_id, exc)
        return None


def verify_razorpay_signature(order_id, payment_id, signature):
    """Verify Razorpay payment signature using HMAC-SHA256(order_id + '|' + payment_id, KEY_SECRET)."""
    _, key_secret = get_razorpay_credentials()
    if not key_secret:
        raise RazorpayAuthError("Razorpay secret key is not configured.")

    if not order_id or not payment_id or not signature:
        return False

    message = f"{order_id}|{payment_id}".encode('utf-8')
    expected_signature = hmac.new(
        key_secret.encode('utf-8'),
        message,
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_signature, str(signature)):
        return False

    # Also validate through the official SDK utility when available
    try:
        client = get_razorpay_client()
        client.utility.verify_payment_signature({
            'razorpay_order_id': order_id,
            'razorpay_payment_id': payment_id,
            'razorpay_signature': signature,
        })
    except SignatureVerificationError:
        return False

    return True
