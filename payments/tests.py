from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import TestCase, override_settings

from catalog.models import Product, ProductStatus
from orders.models import Order, OrderItem
from payments.services import create_stripe_checkout


@override_settings(STRIPE_SECRET_KEY="sk_test_demo")
class StripeCheckoutTests(TestCase):
    def test_stripe_checkout_uses_order_total_when_shipping_is_present(self):
        product = Product.objects.create(
            title="Stripe Shipping Test",
            slug="stripe-shipping-test",
            sku="STRIPE-001",
            price=Decimal("25.00"),
            status=ProductStatus.ACTIVE,
        )
        order = Order.objects.create(
            status="pending_payment",
            payment_provider="stripe",
            customer_first_name="Lora",
            customer_last_name="Treasures",
            customer_email="lora@example.com",
            shipping_address_line1="123 Main St",
            shipping_city="Seattle",
            shipping_state="WA",
            shipping_postal_code="98101",
            shipping_country="US",
            subtotal=Decimal("25.00"),
            shipping_amount=Decimal("6.95"),
        )
        OrderItem.objects.create(
            order=order,
            product=product,
            title_snapshot=product.title,
            price_snapshot=Decimal("25.00"),
            quantity=1,
            line_total=Decimal("25.00"),
        )

        fake_session = SimpleNamespace(id="cs_test_123", url="https://checkout.stripe.test/session")
        stripe_create = Mock(return_value=fake_session)

        with patch("payments.services._stripe_client", return_value=SimpleNamespace(checkout=SimpleNamespace(Session=SimpleNamespace(create=stripe_create)))):
            checkout_url = create_stripe_checkout(
                order,
                success_url="https://example.com/success",
                cancel_url="https://example.com/cancel",
            )

        self.assertEqual(checkout_url, fake_session.url)
        line_items = stripe_create.call_args.kwargs["line_items"]
        self.assertEqual(len(line_items), 1)
        self.assertEqual(line_items[0]["price_data"]["unit_amount"], 3195)
