"""Webhook and AJAX endpoints for Stripe and PayPal checkout flows."""

import json
import logging

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from orders.models import Order, OrderStatus
from orders.views import ORDER_SESSION_KEY
from payments.services import capture_paypal_order, create_paypal_order, mark_order_paid

logger = logging.getLogger(__name__)


def _json_error(detail: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"detail": detail}, status=status)


def _load_json(request):
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return None


def _get_session_order(request, provider: str) -> Order | None:
    order_pk = request.session.get(ORDER_SESSION_KEY)
    if not order_pk:
        return None

    try:
        order = Order.objects.prefetch_related("items").get(pk=order_pk)
    except Order.DoesNotExist:
        return None

    if order.payment_provider != provider:
        return None
    return order


@method_decorator(csrf_exempt, name="dispatch")
class StripeWebhookView(View):
    def post(self, request):
        webhook_secret = getattr(settings, "STRIPE_WEBHOOK_SECRET", "")
        if not webhook_secret:
            logger.warning("Stripe webhook called without STRIPE_WEBHOOK_SECRET configured.")
            return HttpResponse(status=503)

        import stripe

        try:
            event = stripe.Webhook.construct_event(
                payload=request.body,
                sig_header=request.headers.get("Stripe-Signature", ""),
                secret=webhook_secret,
            )
        except ValueError:
            logger.warning("Stripe webhook rejected invalid JSON payload.")
            return HttpResponse(status=400)
        except stripe.error.SignatureVerificationError:
            logger.warning("Stripe webhook rejected invalid signature.")
            return HttpResponse(status=400)

        if event["type"] not in {
            "checkout.session.completed",
            "checkout.session.async_payment_succeeded",
        }:
            return HttpResponse(status=200)

        try:
            session = event["data"]["object"]
            order_number = (
                session.get("metadata", {}).get("order_number")
                or session.get("client_reference_id", "")
            )
            provider_order_id = session.get("id", "")
            provider_payment_id = session.get("payment_intent", "")
        except (KeyError, TypeError):
            logger.error("Stripe webhook: unexpected payload structure.")
            return HttpResponse(status=400)

        try:
            order = Order.objects.get(order_number=order_number, payment_provider="stripe")
        except Order.DoesNotExist:
            logger.error(
                "Stripe webhook: no Order found for order_number=%s.",
                order_number,
            )
            return HttpResponse(status=200)

        mark_order_paid(
            order,
            provider_order_id=provider_order_id,
            provider_payment_id=provider_payment_id,
        )
        logger.info("Stripe webhook: order %s finalized.", order.order_number)
        return HttpResponse(status=200)


class PayPalCreateOrderView(View):
    def post(self, request):
        order = _get_session_order(request, provider="paypal")
        if order is None:
            return _json_error("No pending PayPal order found in this session.", status=404)
        if order.status == OrderStatus.PAID and order.provider_order_id:
            return JsonResponse({"id": order.provider_order_id})

        payload = _load_json(request)
        if payload is None:
            return _json_error("Request body must be valid JSON.")
        requested_order_number = payload.get("order_number", "")
        if requested_order_number and requested_order_number != order.order_number:
            return _json_error("Order mismatch for PayPal checkout.", status=409)

        try:
            paypal_order_id = create_paypal_order(order)
        except Exception as exc:
            logger.exception("PayPal order creation failed for %s.", order.order_number)
            return _json_error(str(exc), status=502)

        return JsonResponse({"id": paypal_order_id})


class PayPalCaptureOrderView(View):
    def post(self, request):
        order = _get_session_order(request, provider="paypal")
        if order is None:
            return _json_error("No pending PayPal order found in this session.", status=404)

        payload = _load_json(request)
        if payload is None:
            return _json_error("Request body must be valid JSON.")

        requested_order_number = payload.get("order_number", "")
        if requested_order_number and requested_order_number != order.order_number:
            return _json_error("Order mismatch for PayPal capture.", status=409)

        paypal_order_id = payload.get("paypal_order_id") or payload.get("orderID")
        if not paypal_order_id:
            return _json_error("Missing PayPal order ID.")

        try:
            capture_id = capture_paypal_order(order, paypal_order_id)
        except Exception as exc:
            logger.exception("PayPal capture failed for %s.", order.order_number)
            return _json_error(str(exc), status=502)

        return JsonResponse(
            {
                "capture_id": capture_id,
                "redirect_url": reverse("checkout_success"),
            }
        )
