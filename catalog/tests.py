from decimal import Decimal

from django.test import TestCase

from inventory.models import InventoryItem

from .models import Product, ProductStatus


class ProductSignalTests(TestCase):
    def test_product_creation_also_creates_inventory_item(self):
        product = Product.objects.create(
            title="Signal Test Necklace",
            slug="signal-test-necklace",
            sku="SIG-001",
            price=Decimal("49.00"),
            cost=None,
            status=ProductStatus.ACTIVE,
        )

        inventory_item = InventoryItem.objects.get(product=product)

        self.assertEqual(inventory_item.quantity_available, 0)
        self.assertEqual(inventory_item.low_stock_threshold, 0)

    def test_product_cost_allows_unknown_value(self):
        product = Product.objects.create(
            title="Unknown Cost Bracelet",
            slug="unknown-cost-bracelet",
            sku="SIG-002",
            price=Decimal("21.00"),
            cost=None,
            status=ProductStatus.DRAFT,
        )

        self.assertIsNone(product.cost)
