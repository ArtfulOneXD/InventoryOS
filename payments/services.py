"""Stripe and PayPal payment helpers for order checkout."""

import logging

import requests
from django.conf import settings

from inventory.services import reduce_stock_for_order
from orders.models import OrderStatus

logger = logging.getLogger(__name__)

PAYMENT_PROVIDER_CHOICES = (
    ("stripe", "Credit / Debit Card"),
    ("paypal", "PayPal"),
)


class PaymentConfigurationError(RuntimeError):
    """Raised when a payment provider is selected but not configured."""


def is_stripe_enabled() -> bool:
    return bool(getattr(settings, "STRIPE_SECRET_KEY", ""))


def is_paypal_enabled() -> bool:
    return bool(
        getattr(settings, "PAYPAL_CLIENT_ID", "")
        and getattr(settings, "PAYPAL_CLIENT_SECRET", "")
    )


def is_payment_provider_enabled(provider: str) -> bool:
    if provider == "stripe":
        return is_stripe_enabled()
    if provider == "paypal":
        return is_paypal_enabled()
    return False


def _decimal_to_cents(amount) -> int:
    return int(amount * 100)


def _stripe_client():
    if not is_stripe_enabled():
        raise PaymentConfigurationError("Stripe is not configured.")

    import stripe

    stripe.api_key = settings.STRIPE_SECRET_KEY
    return stripe


def create_stripe_checkout(order, success_url: str, cancel_url: str) -> str:
    """
    Create a Stripe-hosted Checkout Session for *order* and return the redirect URL.

    Stripe recommends webhooks for fulfillment, so this helper only creates the
    session and stores provider references on the order.
    """
    stripe = _stripe_client()

    session = stripe.checkout.Session.create(
        mode="payment",
        customer_email=order.customer_email,
        client_reference_id=order.order_number,
        success_url=f"{success_url}?session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=cancel_url,
        line_items=[
            {
                "price_data": {
                    "currency": "usd",
                    "product_data": {"name": item.title_snapshot},
                    "unit_amount": _decimal_to_cents(item.price_snapshot),
                },
                "quantity": item.quantity,
            }
            for item in order.items.all()
        ],
        metadata={"order_number": order.order_number},
        payment_intent_data={"metadata": {"order_number": order.order_number}},
    )

    order.square_order_id = session.id
    order.square_checkout_url = session.url
    order.save(update_fields=["square_order_id", "square_checkout_url", "updated_at"])
    return session.url


def _paypal_base_url() -> str:
    return getattr(settings, "PAYPAL_BASE_URL", "https://api-m.sandbox.paypal.com").rstrip("/")


def _paypal_request_headers(access_token: str, extra_headers: dict | None = None) -> dict:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    return headers


def _paypal_access_token() -> str:
    if not is_paypal_enabled():
        raise PaymentConfigurationError("PayPal is not configured.")

    response = requests.post(
        f"{_paypal_base_url()}/v1/oauth2/token",
        auth=(settings.PAYPAL_CLIENT_ID, settings.PAYPAL_CLIENT_SECRET),
        data={"grant_type": "client_credentials"},
        headers={"Accept": "application/json", "Accept-Language": "en_US"},
        timeout=30,
    )
    if not response.ok:
        raise RuntimeError(f"PayPal auth failed: {response.text}")
    return response.json()["access_token"]


def create_paypal_order(order) -> str:
    """Create or reuse a PayPal order ID for the given internal order."""
    if order.square_order_id:
        return order.square_order_id

    access_token = _paypal_access_token()
    response = requests.post(
        f"{_paypal_base_url()}/v2/checkout/orders",
        headers=_paypal_request_headers(
            access_token,
            extra_headers={"PayPal-Request-Id": f"{order.order_number}-create"},
        ),
        json={
            "intent": "CAPTURE",
            "purchase_units": [
                {
                    "reference_id": order.order_number,
                    "custom_id": order.order_number,
                    "description": f"Order {order.order_number}",
                    "amount": {
                        "currency_code": "USD",
                        "value": f"{order.subtotal:.2f}",
                    },
                }
            ],
        },
        timeout=30,
    )
    if not response.ok:
        raise RuntimeError(f"PayPal order creation failed: {response.text}")

    paypal_order_id = response.json()["id"]
    order.square_order_id = paypal_order_id
    order.save(update_fields=["square_order_id", "updated_at"])
    return paypal_order_id


def capture_paypal_order(order, paypal_order_id: str) -> str:
    """Capture an approved PayPal order and return the provider capture ID."""
    if order.status == OrderStatus.PAID:
        return order.square_payment_id or ""
    if order.square_order_id and order.square_order_id != paypal_order_id:
        raise RuntimeError("The PayPal order ID did not match the pending order.")

    access_token = _paypal_access_token()
    response = requests.post(
        f"{_paypal_base_url()}/v2/checkout/orders/{paypal_order_id}/capture",
        headers=_paypal_request_headers(
            access_token,
            extra_headers={"PayPal-Request-Id": f"{order.order_number}-capture"},
        ),
        timeout=30,
    )
    if not response.ok:
        raise RuntimeError(f"PayPal capture failed: {response.text}")

    data = response.json()
    capture_id = ""
    for purchase_unit in data.get("purchase_units", []):
        captures = purchase_unit.get("payments", {}).get("captures", [])
        if captures:
            capture_id = captures[0].get("id", "")
            break
    if not capture_id:
        raise RuntimeError("PayPal capture succeeded but no capture ID was returned.")

    mark_order_paid(
        order,
        provider_order_id=paypal_order_id,
        provider_payment_id=capture_id,
    )
    return capture_id


def mark_order_paid(order, provider_order_id: str = "", provider_payment_id: str = "") -> bool:
    """
    Idempotently mark an order as paid and trigger stock reduction + confirmation email.

    The Order model still uses Square-named provider reference fields; this helper
    treats them as generic external order/payment IDs so we can support Stripe and
    PayPal without changing the database schema first.
    """
    updated_fields = []
    if provider_order_id and order.square_order_id != provider_order_id:
        order.square_order_id = provider_order_id
        updated_fields.append("square_order_id")
    if provider_payment_id and order.square_payment_id != provider_payment_id:
        order.square_payment_id = provider_payment_id
        updated_fields.append("square_payment_id")
    if order.status != OrderStatus.PAID:
        order.status = OrderStatus.PAID
        updated_fields.append("status")

    if updated_fields:
        updated_fields.append("updated_at")
        order.save(update_fields=updated_fields)
    elif order.status == OrderStatus.PAID:
        return False

    errors = reduce_stock_for_order(order)
    if errors:
        logger.error(
            "Payment finalization stock errors for order %s: %s",
            order.order_number,
            errors,
        )

    try:
        send_order_confirmation_email(order)
    except Exception:
        logger.exception(
            "Order confirmation email stub raised for order %s.",
            order.order_number,
        )

    return True


def send_order_confirmation_email(order) -> None:
    """
    Stub — send a confirmation email to the customer after payment is confirmed.
    Fill in with Django's email backend when ready.
    Call this after the webhook confirms payment; wrap the call in try/except
    so email failure never blocks the order confirmation flow.
    """
    # TODO: render an email template and send via django.core.mail.send_mail
    logger.info(
        "Order confirmation email stub called for order %s (%s).",
        order.order_number,
        order.customer_email,
    )
