from django.db import transaction

from .exceptions import InsufficientStockError, InvalidStockQuantityError
from .models import InventoryItem, InventoryLedger, InventoryReason


def _validate_positive_quantity(quantity):
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise InvalidStockQuantityError("Quantity must be a positive integer.")


def _apply_stock_movement(product_id, delta, reason, actor, note=""):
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
            note=note,
        )

        return inventory_item


def receive_stock(product_id, quantity, actor, note=""):
    _validate_positive_quantity(quantity)
    return _apply_stock_movement(
        product_id=product_id,
        delta=quantity,
        reason=InventoryReason.PURCHASE,
        actor=actor,
        note=note,
    )


def sell_stock(product_id, quantity, actor, note=""):
    _validate_positive_quantity(quantity)
    return _apply_stock_movement(
        product_id=product_id,
        delta=-quantity,
        reason=InventoryReason.SALE,
        actor=actor,
        note=note,
    )


def adjust_stock(product_id, delta, actor, note=""):
    if delta == 0:
        raise InvalidStockQuantityError("Delta must be non-zero.")

    return _apply_stock_movement(
        product_id=product_id,
        delta=delta,
        reason=InventoryReason.MANUAL_ADJUSTMENT,
        actor=actor,
        note=note,
    )
