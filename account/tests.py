from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from catalog.models import Product, ProductStatus, ProductVariant
from orders.models import Order, OrderItem, OrderStatus
from storefront.models import PersistentCartItem


class OrderReorderTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="reorder@example.com",
            email="reorder@example.com",
            password="test-pass-123",
        )
        self.product = Product.objects.create(
            title="Reorder Bracelet",
            slug="reorder-bracelet",
            sku="REORDER-001",
            price=Decimal("18.00"),
            status=ProductStatus.ACTIVE,
        )
        self.variant = ProductVariant.objects.get(product=self.product, is_default=True)
        self.variant.inventory_item.quantity_available = 4
        self.variant.inventory_item.save(update_fields=["quantity_available"])
        self.order = Order.objects.create(
            user=self.user,
            status=OrderStatus.PAID,
            payment_provider="stripe",
            customer_first_name="Lora",
            customer_last_name="Treasures",
            customer_email="reorder@example.com",
            shipping_address_line1="123 Main St",
            shipping_city="Seattle",
            shipping_state="WA",
            shipping_postal_code="98101",
            shipping_country="US",
            subtotal=Decimal("36.00"),
        )
        OrderItem.objects.create(
            order=self.order,
            product=self.product,
            variant=self.variant,
            title_snapshot=self.product.title,
            price_snapshot=Decimal("18.00"),
            quantity=2,
            line_total=Decimal("36.00"),
        )

    def test_reorder_adds_items_to_customer_cart(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("account_order_reorder", args=[self.order.order_number]))

        self.assertRedirects(response, reverse("storefront:cart"))
        self.assertEqual(PersistentCartItem.objects.get(user=self.user, variant=self.variant).quantity, 2)
