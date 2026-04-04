"""
Square payment integration and order-level payment helpers.

Square SDK used: squareup >= 44
"""

import logging
import uuid

from django.conf import settings

logger = logging.getLogger(__name__)


def _square_client():
    from square.client import Square, SquareEnvironment

    env = (
        SquareEnvironment.PRODUCTION
        if getattr(settings, "SQUARE_ENVIRONMENT", "sandbox").lower() == "production"
        else SquareEnvironment.SANDBOX
    )
    return Square(token=settings.SQUARE_ACCESS_TOKEN, environment=env)


def create_square_checkout(order) -> str:
    """
    Create a Square-hosted payment link for *order* and return the checkout URL.

    Side effects:
    - Stores square_order_id and square_checkout_url on the Order record.

    Mapping to Square request
    ─────────────────────────
    Our OrderItem.title_snapshot  → Square line_item.name
    Our OrderItem.price_snapshot  → Square base_price_money (in cents)
    Our OrderItem.quantity        → Square line_item.quantity (string)
    Our Order.order_number        → Square order.reference_id  (for traceability)
    Our Order.customer_email      → pre_populated_data.buyer_email

    Square references saved back on Order
    ──────────────────────────────────────
    square_order_id      → payment_link.order_id  (used to match webhook events)
    square_checkout_url  → payment_link.url        (redirect target for customer)
    """
    sq = _square_client()

    line_items = [
        {
            "name": item.title_snapshot,
            "quantity": str(item.quantity),
            "base_price_money": {
                "amount": int(item.price_snapshot * 100),  # Square wants cents
                "currency": "USD",
            },
        }
        for item in order.items.all()
    ]

    redirect_url = settings.SQUARE_REDIRECT_URL  # e.g. https://your-domain.com/checkout/success/

    result = sq.checkout.payment_links.create(
        idempotency_key=str(uuid.uuid4()),
        order={
            "location_id": settings.SQUARE_LOCATION_ID,
            "reference_id": order.order_number,
            "line_items": line_items,
        },
        checkout_options={
            "redirect_url": redirect_url,
            "ask_for_shipping_address": False,
        },
        pre_populated_data={
            "buyer_email": order.customer_email,
        },
    )

    if result.errors:
        error_detail = "; ".join(
            f"{e.get('category')}: {e.get('detail')}" for e in result.errors
        )
        raise RuntimeError(f"Square checkout creation failed: {error_detail}")

    link = result.payment_link
    order.square_order_id = link.order_id
    order.square_checkout_url = link.url
    order.save(update_fields=["square_order_id", "square_checkout_url", "updated_at"])

    return link.url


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
