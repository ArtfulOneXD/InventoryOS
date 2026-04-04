from django.db import transaction

from .exceptions import InsufficientStockError
from .models import InventoryItem, InventoryLedger


def adjust_stock(product_id, delta, reason, actor, order_id=None, note=""):
    with transaction.atomic():
        inventory_item = (
            InventoryItem.objects.select_for_update()
            .select_related("product")
            .get(product_id=product_id)
        )

        resulting_quantity = inventory_item.quantity_available + delta
        if resulting_quantity < 0:
            raise InsufficientStockError("Insufficient stock for requested adjustment.")

        inventory_item.quantity_available = resulting_quantity
        inventory_item.save(update_fields=["quantity_available", "updated_at"])

        InventoryLedger.objects.create(
            product=inventory_item.product,
            sku_snapshot=inventory_item.product.sku,
            actor=actor,
            reason=reason,
            delta=delta,
            resulting_quantity=resulting_quantity,
            order_id=order_id,
            note=note,
        )

        return inventory_item
