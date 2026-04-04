"""
Square webhook receiver.

Square sends a POST to /api/square/webhook/ for every event.
We handle payment.completed to:
  1. Validate the HMAC-SHA256 signature.
  2. Look up the internal Order by square_order_id.
  3. Idempotently mark the order paid.
  4. Reduce inventory via the existing service layer.
  5. Send a confirmation email stub.

Signature algorithm (Square docs):
  HMAC-SHA256( notification_url + raw_body, key )
  Base64-encode the digest, compare to x-square-hmacsha256-signature header.
"""

import base64
import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.http import HttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from inventory.services import reduce_stock_for_order
from orders.models import Order, OrderStatus
from payments.services import send_order_confirmation_email

logger = logging.getLogger(__name__)


def _verify_signature(body: bytes, signature: str, key: str, url: str) -> bool:
    """Return True if the Square HMAC-SHA256 signature is valid."""
    msg = (url + body.decode("utf-8")).encode("utf-8")
    expected = base64.b64encode(
        hmac.new(key.encode("utf-8"), msg, hashlib.sha256).digest()
    ).decode()
    return hmac.compare_digest(expected, signature)


@method_decorator(csrf_exempt, name="dispatch")
class SquareWebhookView(View):
    def post(self, request):
        body = request.body  # must read before any parsing

        skip_sig = getattr(settings, "SQUARE_WEBHOOK_SKIP_SIGNATURE", "false").lower() == "true"

        if not skip_sig:
            signature = request.headers.get("x-square-hmacsha256-signature", "")
            key = settings.SQUARE_WEBHOOK_SIGNATURE_KEY
            url = settings.SQUARE_WEBHOOK_NOTIFICATION_URL
            if not _verify_signature(body, signature, key, url):
                logger.warning("Square webhook: invalid signature rejected.")
                return HttpResponse(status=403)

        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            logger.error("Square webhook: non-JSON body received.")
            return HttpResponse(status=400)

        event_type = payload.get("type", "")
        if event_type != "payment.completed":
            # Acknowledge events we don't handle so Square doesn't retry.
            return HttpResponse(status=200)

        try:
            payment = payload["data"]["object"]["payment"]
            square_payment_id = payment["id"]
            square_order_id = payment.get("order_id", "")
        except (KeyError, TypeError):
            logger.error("Square webhook: unexpected payload structure for payment.completed.")
            return HttpResponse(status=400)

        # Look up the internal Order.
        try:
            order = Order.objects.get(square_order_id=square_order_id)
        except Order.DoesNotExist:
            logger.error(
                "Square webhook: no Order found for square_order_id=%s.", square_order_id
            )
            return HttpResponse(status=200)  # 200 to stop Square retrying

        # Idempotency — do nothing if already paid.
        if order.status == OrderStatus.PAID:
            logger.info("Square webhook: order %s already marked paid, skipping.", order.order_number)
            return HttpResponse(status=200)

        # Mark paid.
        order.status = OrderStatus.PAID
        order.square_payment_id = square_payment_id
        order.save(update_fields=["status", "square_payment_id", "updated_at"])
        logger.info("Square webhook: order %s marked PAID.", order.order_number)

        # Reduce inventory — errors are logged but never crash the webhook.
        errors = reduce_stock_for_order(order)
        if errors:
            logger.error(
                "Square webhook: stock reduction errors for order %s: %s",
                order.order_number,
                errors,
            )

        # Confirmation email stub.
        try:
            send_order_confirmation_email(order)
        except Exception:
            logger.exception(
                "Square webhook: email stub raised for order %s.", order.order_number
            )

        return HttpResponse(status=200)
