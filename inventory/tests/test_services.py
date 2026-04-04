import threading
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase

from catalog.models import Product, ProductStatus
from inventory.exceptions import InsufficientStockError
from inventory.models import InventoryItem, InventoryLedger, InventoryReason
from inventory.services import adjust_stock


class AdjustStockServiceTests(TestCase):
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
        self.inventory_item = InventoryItem.objects.create(
            product=self.product,
            quantity_available=10,
            low_stock_threshold=2,
        )

    def test_stock_decrement_works(self):
        inventory_item = adjust_stock(
            product_id=self.product.id,
            delta=-3,
            reason=InventoryReason.SALE,
            actor=self.user,
        )

        self.assertEqual(inventory_item.quantity_available, 7)
        self.inventory_item.refresh_from_db()
        self.assertEqual(self.inventory_item.quantity_available, 7)

    def test_insufficient_stock_raises_error(self):
        with self.assertRaises(InsufficientStockError):
            adjust_stock(
                product_id=self.product.id,
                delta=-11,
                reason=InventoryReason.SALE,
                actor=self.user,
            )

        self.inventory_item.refresh_from_db()
        self.assertEqual(self.inventory_item.quantity_available, 10)
        self.assertEqual(InventoryLedger.objects.count(), 0)

    def test_transaction_is_atomic_if_ledger_write_fails(self):
        with patch("inventory.services.InventoryLedger.objects.create", side_effect=RuntimeError("ledger write failed")):
            with self.assertRaises(RuntimeError):
                adjust_stock(
                    product_id=self.product.id,
                    delta=-2,
                    reason=InventoryReason.ADJUSTMENT,
                    actor=self.user,
                )

        self.inventory_item.refresh_from_db()
        self.assertEqual(self.inventory_item.quantity_available, 10)
        self.assertEqual(InventoryLedger.objects.count(), 0)

    def test_ledger_entry_is_created_on_each_mutation(self):
        adjust_stock(
            product_id=self.product.id,
            delta=-3,
            reason=InventoryReason.SALE,
            actor=self.user,
        )
        adjust_stock(
            product_id=self.product.id,
            delta=2,
            reason=InventoryReason.RETURN,
            actor=self.user,
        )

        ledger_entries = list(
            InventoryLedger.objects.order_by("created_at").values_list(
                "reason",
                "delta",
                "resulting_quantity",
            )
        )

        self.assertEqual(InventoryLedger.objects.count(), 2)
        self.assertEqual(
            ledger_entries,
            [
                (InventoryReason.SALE, -3, 7),
                (InventoryReason.RETURN, 2, 9),
            ],
        )


class AdjustStockConcurrencyTests(TransactionTestCase):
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
        InventoryItem.objects.create(
            product=self.product,
            quantity_available=1,
            low_stock_threshold=0,
        )

    def test_concurrent_decrements_against_quantity_one_only_allow_one_success(self):
        barrier = threading.Barrier(2)
        results = []
        errors = []
        lock = threading.Lock()

        def worker():
            close_old_connections()
            thread_connection = connections["default"]
            try:
                barrier.wait()
                adjust_stock(
                    product_id=self.product.id,
                    delta=-1,
                    reason=InventoryReason.SALE,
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
