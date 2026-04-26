from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from catalog.models import Product, ProductStatus, ProductVariant
from storefront.cart import CART_KEY

from .models import Order, OrderStatus
from .views import ORDER_SESSION_KEY


class CheckoutFlowTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(
            title="Checkout Test Necklace",
            slug="checkout-test-necklace",
            sku="CHECKOUT-001",
            price=Decimal("25.00"),
            status=ProductStatus.ACTIVE,
        )
        self.variant = ProductVariant.objects.get(product=self.product, is_default=True)
        inventory_item = self.variant.inventory_item
        inventory_item.quantity_available = 5
        inventory_item.save(update_fields=["quantity_available"])

    def _checkout_payload(self, **overrides):
        payload = {
            "first_name": "Lora",
            "last_name": "Treasures",
            "email": "lora@example.com",
            "phone": "555-555-5555",
            "address_line1": "123 Main St",
            "address_line2": "",
            "city": "Seattle",
            "state": "WA",
            "postal_code": "98101",
            "country": "US",
            "shipping_method": "standard",
            "notes": "",
            "payment_provider": "stripe",
        }
        payload.update(overrides)
        return payload

    def _set_cart(self):
        session = self.client.session
        session[CART_KEY] = {
            str(self.variant.pk): {
                "qty": 1,
                "price": str(self.variant.price),
                "title": self.product.title,
                "product_id": str(self.product.pk),
                "variant_id": str(self.variant.pk),
                "option_label": self.variant.option_label,
            }
        }
        session.save()

    def _create_order(self, *, status: str, payment_provider: str = "stripe") -> Order:
        return Order.objects.create(
            status=status,
            payment_provider=payment_provider,
            customer_first_name="Lora",
            customer_last_name="Treasures",
            customer_email="lora@example.com",
            shipping_address_line1="123 Main St",
            shipping_city="Seattle",
            shipping_state="WA",
            shipping_postal_code="98101",
            shipping_country="US",
            subtotal=Decimal("25.00"),
        )

    def test_authenticated_checkout_links_order_to_user(self):
        user = get_user_model().objects.create_user(
            username="customer@example.com",
            email="customer@example.com",
            password="test-pass-123",
        )
        self.client.force_login(user)
        self._set_cart()

        with patch("orders.views.create_stripe_checkout", return_value="https://checkout.example/session"):
            response = self.client.post(reverse("checkout"), data=self._checkout_payload())

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "https://checkout.example/session")
        order = Order.objects.get()
        self.assertEqual(order.user, user)
        self.assertEqual(order.shipping_method, "standard")
        self.assertEqual(order.shipping_amount, Decimal("6.95"))
        self.assertEqual(order.total, Decimal("31.95"))

    def test_checkout_success_keeps_cart_until_payment_is_confirmed(self):
        order = self._create_order(status=OrderStatus.PENDING_PAYMENT)
        session = self.client.session
        session[CART_KEY] = {
            "demo-item": {
                "qty": 1,
                "price": "25.00",
                "title": "Keep Me",
                "product_id": str(self.product.pk),
                "variant_id": str(self.variant.pk),
                "option_label": "",
            }
        }
        session[ORDER_SESSION_KEY] = order.pk
        session.save()

        response = self.client.get(reverse("checkout_success"))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["payment_confirmed"])
        session = self.client.session
        self.assertEqual(session[CART_KEY]["demo-item"]["title"], "Keep Me")
        self.assertEqual(session[ORDER_SESSION_KEY], order.pk)

    def test_checkout_success_clears_cart_once_payment_is_confirmed(self):
        order = self._create_order(status=OrderStatus.PAID)
        session = self.client.session
        session[CART_KEY] = {
            "demo-item": {
                "qty": 1,
                "price": "25.00",
                "title": "Remove Me",
                "product_id": str(self.product.pk),
                "variant_id": str(self.variant.pk),
                "option_label": "",
            }
        }
        session[ORDER_SESSION_KEY] = order.pk
        session.save()

        response = self.client.get(reverse("checkout_success"))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["payment_confirmed"])
        session = self.client.session
        self.assertEqual(session.get(CART_KEY), {})
        self.assertNotIn(ORDER_SESSION_KEY, session)

    def test_checkout_success_can_find_paid_order_by_provider_order_id(self):
        order = self._create_order(status=OrderStatus.PAID)
        order.provider_order_id = "cs_test_123"
        order.save(update_fields=["provider_order_id", "updated_at"])

        response = self.client.get(reverse("checkout_success"), {"session_id": "cs_test_123"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["order"], order)
        self.assertTrue(response.context["payment_confirmed"])

    def test_paypal_checkout_sets_csrf_cookie_for_guest_flow(self):
        order = self._create_order(status=OrderStatus.PENDING_PAYMENT, payment_provider="paypal")
        session = self.client.session
        session[ORDER_SESSION_KEY] = order.pk
        session.save()

        response = self.client.get(reverse("paypal_checkout"))

        self.assertEqual(response.status_code, 200)
        self.assertIn("csrftoken", response.cookies)
