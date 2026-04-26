import threading
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase

from catalog.models import Product, ProductStatus, ProductVariant
from inventory.exceptions import InsufficientStockError
from inventory.models import InventoryItem, InventoryLedger, InventoryReason
from inventory.services import adjust_stock, adjust_stock_variant, receive_stock, sell_stock
from orders.models import Order, OrderItem


class InventoryServiceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="tester",
            password="password123",
        )
        self.product = Product.objects.create(
            title="Phase 1 Product",
            slug="phase-1-product",
            sku="PHASE1-001",
            description="",
            price=Decimal("19.99"),
            status=ProductStatus.ACTIVE,
        )
        self.inventory_item = self.product.inventory_item
        self.inventory_item.quantity_available = 10
        self.inventory_item.low_stock_threshold = 2
        self.inventory_item.save(update_fields=["quantity_available", "low_stock_threshold", "updated_at"])

    def test_receive_stock_increases_quantity_and_writes_purchase_ledger_entry(self):
        inventory_item = receive_stock(
            product_id=self.product.id,
            quantity=5,
            actor=self.user,
            note="supplier delivery",
        )

        self.assertEqual(inventory_item.quantity_available, 15)
        self.inventory_item.refresh_from_db()
        self.assertEqual(self.inventory_item.quantity_available, 15)

        ledger_entry = InventoryLedger.objects.get()
        self.assertEqual(ledger_entry.reason, InventoryReason.PURCHASE)
        self.assertEqual(ledger_entry.delta, 5)
        self.assertEqual(ledger_entry.resulting_quantity, 15)

    def test_sell_stock_decreases_quantity_and_writes_sale_ledger_entry(self):
        inventory_item = sell_stock(
            product_id=self.product.id,
            quantity=3,
            actor=self.user,
            note="customer sale",
        )

        self.assertEqual(inventory_item.quantity_available, 7)
        self.inventory_item.refresh_from_db()
        self.assertEqual(self.inventory_item.quantity_available, 7)

        ledger_entry = InventoryLedger.objects.get()
        self.assertEqual(ledger_entry.reason, InventoryReason.SALE)
        self.assertEqual(ledger_entry.delta, -3)
        self.assertEqual(ledger_entry.resulting_quantity, 7)

    def test_sell_stock_raises_insufficient_stock_when_stock_is_insufficient(self):
        with self.assertRaises(InsufficientStockError):
            sell_stock(
                product_id=self.product.id,
                quantity=11,
                actor=self.user,
            )

        self.inventory_item.refresh_from_db()
        self.assertEqual(self.inventory_item.quantity_available, 10)
        self.assertEqual(InventoryLedger.objects.count(), 0)

    def test_adjust_stock_with_positive_delta_updates_quantity_and_writes_manual_adjustment(self):
        inventory_item = adjust_stock(
            product_id=self.product.id,
            delta=4,
            actor=self.user,
            note="manual count correction",
        )

        self.assertEqual(inventory_item.quantity_available, 14)
        self.inventory_item.refresh_from_db()
        self.assertEqual(self.inventory_item.quantity_available, 14)

        ledger_entry = InventoryLedger.objects.get()
        self.assertEqual(ledger_entry.reason, InventoryReason.MANUAL_ADJUSTMENT)
        self.assertEqual(ledger_entry.delta, 4)
        self.assertEqual(ledger_entry.resulting_quantity, 14)

    def test_adjust_stock_with_negative_delta_updates_quantity_and_writes_manual_adjustment(self):
        inventory_item = adjust_stock(
            product_id=self.product.id,
            delta=-4,
            actor=self.user,
            note="manual shrinkage correction",
        )

        self.assertEqual(inventory_item.quantity_available, 6)
        self.inventory_item.refresh_from_db()
        self.assertEqual(self.inventory_item.quantity_available, 6)

        ledger_entry = InventoryLedger.objects.get()
        self.assertEqual(ledger_entry.reason, InventoryReason.MANUAL_ADJUSTMENT)
        self.assertEqual(ledger_entry.delta, -4)
        self.assertEqual(ledger_entry.resulting_quantity, 6)

    def test_inventory_item_low_stock_helper_behaves_correctly(self):
        self.assertFalse(self.inventory_item.is_low_stock)

        self.inventory_item.quantity_available = 2
        self.inventory_item.save(update_fields=["quantity_available", "updated_at"])
        self.inventory_item.refresh_from_db()
        self.assertTrue(self.inventory_item.is_low_stock)

        self.inventory_item.quantity_available = 1
        self.inventory_item.save(update_fields=["quantity_available", "updated_at"])
        self.inventory_item.refresh_from_db()
        self.assertTrue(self.inventory_item.is_low_stock)

    def test_transaction_is_atomic_if_ledger_write_fails(self):
        with patch("inventory.services.InventoryLedger.objects.create", side_effect=RuntimeError("ledger write failed")):
            with self.assertRaises(RuntimeError):
                sell_stock(
                    product_id=self.product.id,
                    quantity=2,
                    actor=self.user,
                )

        self.inventory_item.refresh_from_db()
        self.assertEqual(self.inventory_item.quantity_available, 10)
        self.assertEqual(InventoryLedger.objects.count(), 0)

    def test_variant_stock_adjustment_writes_product_snapshot_to_ledger(self):
        variant = ProductVariant.objects.create(
            product=self.product,
            sku="PHASE1-001-BLUE",
            price=Decimal("21.99"),
            option_label="Blue",
            option_type="Color",
        )
        InventoryItem.objects.create(
            variant=variant,
            quantity_available=4,
            low_stock_threshold=1,
        )

        inventory_item = adjust_stock_variant(
            variant=variant,
            delta=-1,
            reason=InventoryReason.MANUAL_ADJUSTMENT,
            actor=self.user,
            note="variant count correction",
        )

        ledger_entry = InventoryLedger.objects.get()
        self.assertEqual(inventory_item.quantity_available, 3)
        self.assertEqual(ledger_entry.product, self.product)
        self.assertEqual(ledger_entry.variant, variant)
        self.assertEqual(ledger_entry.sku_snapshot, variant.sku)

    def test_inventory_item_rejects_variant_from_another_product(self):
        other_product = Product.objects.create(
            title="Another Product",
            slug="another-product",
            sku="PHASE1-OTHER-001",
            description="",
            price=Decimal("29.99"),
            status=ProductStatus.ACTIVE,
        )
        other_variant = ProductVariant.objects.get(product=other_product, is_default=True)

        invalid_item = InventoryItem(
            product=self.product,
            variant=other_variant,
            quantity_available=1,
            low_stock_threshold=0,
        )

        with self.assertRaises(ValidationError):
            invalid_item.save()

    def test_reduce_stock_for_order_links_ledger_entry_to_order(self):
        variant = ProductVariant.objects.create(
            product=self.product,
            sku="PHASE1-001-GREEN",
            price=Decimal("21.99"),
            option_label="Green",
            option_type="Color",
        )
        InventoryItem.objects.create(
            variant=variant,
            quantity_available=4,
            low_stock_threshold=1,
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
            subtotal=Decimal("21.99"),
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            variant=variant,
            title_snapshot="Phase 1 Product — Green",
            price_snapshot=Decimal("21.99"),
            quantity=1,
            line_total=Decimal("21.99"),
        )

        from inventory.services import reduce_stock_for_order

        errors = reduce_stock_for_order(order)

        self.assertEqual(errors, [])
        ledger_entry = InventoryLedger.objects.order_by("-created_at").first()
        self.assertEqual(ledger_entry.order, order)


class SellStockConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="concurrency-user",
            password="password123",
        )
        self.product = Product.objects.create(
            title="Concurrent Product",
            slug="concurrent-product",
            sku="PHASE1-CONC-001",
            description="",
            price=Decimal("9.99"),
            status=ProductStatus.ACTIVE,
        )
        self.inventory_item = self.product.inventory_item
        self.inventory_item.quantity_available = 1
        self.inventory_item.low_stock_threshold = 0
        self.inventory_item.save(update_fields=["quantity_available", "low_stock_threshold", "updated_at"])

    def test_concurrent_sells_against_quantity_one_only_allow_one_success(self):
        barrier = threading.Barrier(2)
        results = []
        errors = []
        lock = threading.Lock()

        def worker():
            close_old_connections()
            thread_connection = connections["default"]
            try:
                barrier.wait()
                sell_stock(
                    product_id=self.product.id,
                    quantity=1,
                    actor=self.user,
                )
                with lock:
                    results.append("success")
            except InsufficientStockError:
                with lock:
                    errors.append("insufficient_stock")
            finally:
                thread_connection.close()

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        inventory_item = InventoryItem.objects.get(product=self.product)

        self.assertEqual(len(results), 1)
        self.assertEqual(len(errors), 1)
        self.assertEqual(inventory_item.quantity_available, 0)
        self.assertEqual(InventoryLedger.objects.count(), 1)
