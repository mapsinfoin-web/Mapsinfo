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


class RefundError(Exception):
    """A refund could not be made; the text is safe to show to the shop owner."""


def refund_payment(payment_id, receipt=''):
    """Refund the WHOLE captured payment (normal speed). Returns (refund_id, already_done).
    If Razorpay already shows the payment as fully refunded, nothing new is created (so a double click can never pay twice)."""
    if not payment_id:
        raise RefundError("This order has no Razorpay payment number, so it cannot be refunded here. Refund it in the Razorpay dashboard.")
    try:
        client = get_razorpay_client()
    except RazorpayAuthError as exc:
        raise RefundError("Razorpay keys are not set up on the server.") from exc
    try:
        pay = client.payment.fetch(payment_id)
        total = int(pay.get('amount') or 0)
        already = int(pay.get('amount_refunded') or 0)
        if pay.get('status') == 'refunded' or (total and already >= total):
            return '', True
        if pay.get('status') != 'captured':
            raise RefundError(f"The payment is '{pay.get('status')}', not captured, so there is nothing to refund yet.")
        data = {'amount': total - already, 'speed': 'normal'}
        if receipt:
            data['receipt'] = str(receipt)[:40]
        res = client.payment.refund(payment_id, data)
        return res.get('id', ''), False
    except RefundError:
        raise
    except BadRequestError as exc:
        logger.warning("Razorpay refund rejected for %s: %s", payment_id, exc)
        raise RefundError(f"Razorpay said: {exc}") from exc
    except (GatewayError, ServerError, requests.exceptions.RequestException) as exc:
        logger.error("Razorpay refund error for %s: %s", payment_id, exc)
        raise RefundError("Razorpay could not be reached. Nothing was changed; please try again in a minute.") from exc
    except Exception as exc:
        logger.exception("Unexpected refund error")
        raise RefundError("Unexpected error while talking to Razorpay. Nothing was marked as refunded; check the Razorpay dashboard.") from exc
