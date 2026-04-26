from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from catalog.models import Product, ProductStatus, ProductVariant
from orders.models import Order


class VariantStructureViewTests(TestCase):
    def setUp(self):
        self.staff_user = get_user_model().objects.create_user(
            username="staff-user",
            password="password123",
            is_staff=True,
        )
        self.client.force_login(self.staff_user)
        self.product = Product.objects.create(
            title="Variant Safety Product",
            slug="variant-safety-product",
            sku="VAR-SAFE-001",
            price=Decimal("19.99"),
            status=ProductStatus.ACTIVE,
        )
        self.default_variant = ProductVariant.objects.get(product=self.product, is_default=True)
        self.default_variant.option_label = "Original"
        self.default_variant.option_type = "Color"
        self.default_variant.save()
        self.secondary_variant = ProductVariant.objects.create(
            product=self.product,
            sku="VAR-SAFE-001-BLUE",
            price=Decimal("19.99"),
            option_label="Blue",
            option_type="Color",
            is_active=True,
            is_default=False,
        )

    def test_setting_default_variant_repoints_parent_inventory(self):
        response = self.client.post(
            reverse(
                "dashboard:variant_set_default",
                kwargs={"pk": self.product.pk, "variant_id": self.secondary_variant.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        self.product.refresh_from_db()
        self.product.inventory_item.refresh_from_db()
        self.secondary_variant.refresh_from_db()
        self.assertTrue(self.secondary_variant.is_default)
        self.assertEqual(self.product.inventory_item.variant_id, self.secondary_variant.id)

    def test_cannot_delete_last_remaining_variant(self):
        self.secondary_variant.delete()

        response = self.client.post(
            reverse(
                "dashboard:variant_delete",
                kwargs={"pk": self.product.pk, "variant_id": self.default_variant.pk},
            ),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(ProductVariant.objects.filter(pk=self.default_variant.pk).exists())
        messages = [message.message for message in response.context["messages"]]
        self.assertTrue(any("only variant" in message for message in messages))


class OrderDetailViewTests(TestCase):
    def setUp(self):
        self.staff_user = get_user_model().objects.create_user(
            username="orders-staff",
            password="password123",
            is_staff=True,
        )
        self.client.force_login(self.staff_user)
        self.order = Order.objects.create(
            status="paid",
            payment_provider="paypal",
            provider_order_id="PAYPAL-ORDER-123",
            provider_payment_id="PAYPAL-CAPTURE-456",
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

    def test_order_detail_uses_generic_payment_reference_fields(self):
        response = self.client.get(
            reverse("dashboard:order_detail", kwargs={"order_number": self.order.order_number})
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "PAYPAL-ORDER-123")
        self.assertContains(response, "PAYPAL-CAPTURE-456")
