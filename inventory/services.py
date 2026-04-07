import logging

from django.db import transaction

from .exceptions import InsufficientStockError, InvalidStockQuantityError
from .models import InventoryItem, InventoryLedger, InventoryReason, SaleChannel

logger = logging.getLogger(__name__)


def _validate_positive_quantity(quantity):
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise InvalidStockQuantityError("Quantity must be a positive integer.")


def _apply_stock_movement(product_id, delta, reason, actor, note="", sale_channel=""):
    with transaction.atomic():
        inventory_item = (
            InventoryItem.objects.select_for_update()
            .get(product_id=product_id)
        )

        resulting_quantity = inventory_item.quantity_available + delta
        if resulting_quantity < 0:
            raise InsufficientStockError("Insufficient stock for requested adjustment.")

        inventory_item.quantity_available = resulting_quantity
        inventory_item.save(update_fields=["quantity_available", "updated_at"])

        InventoryLedger.objects.create(
            product=inventory_item.product,
            variant=inventory_item.variant,
            sku_snapshot=inventory_item.product.sku,
            actor=actor,
            reason=reason,
            delta=delta,
            resulting_quantity=resulting_quantity,
            sale_channel=sale_channel,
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


def sell_stock(product_id, quantity, actor, note="", sale_channel=""):
    _validate_positive_quantity(quantity)
    return _apply_stock_movement(
        product_id=product_id,
        delta=-quantity,
        reason=InventoryReason.SALE,
        actor=actor,
        note=note,
        sale_channel=sale_channel,
    )


def sell_stock_variant(variant, quantity, actor, note="", sale_channel=""):
    _validate_positive_quantity(quantity)
    return _apply_stock_movement_for_variant(
        variant=variant,
        delta=-quantity,
        reason=InventoryReason.SALE,
        actor=actor,
        note=note,
        sale_channel=sale_channel,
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


def _apply_stock_movement_for_variant(variant, delta, reason, actor, note="", sale_channel=""):
    """Identical to _apply_stock_movement but operates on a ProductVariant."""
    with transaction.atomic():
        inventory_item = (
            InventoryItem.objects.select_for_update()
            .get(variant=variant)
        )

        resulting_quantity = inventory_item.quantity_available + delta
        if resulting_quantity < 0:
            raise InsufficientStockError("Insufficient stock for requested adjustment.")

        inventory_item.quantity_available = resulting_quantity
        inventory_item.save(update_fields=["quantity_available", "updated_at"])

        InventoryLedger.objects.create(
            product=inventory_item.product or variant.product,
            variant=variant,
            sku_snapshot=variant.sku,
            actor=actor,
            reason=reason,
            delta=delta,
            resulting_quantity=resulting_quantity,
            sale_channel=sale_channel,
            note=note,
        )

        return inventory_item


def adjust_stock_variant(variant, delta, reason, actor=None, sale_channel=None, note=None):
    """
    Apply a manual stock adjustment against a ProductVariant's InventoryItem.
    Keeps existing adjust_stock(product_id, ...) intact for product-level use.
    """
    if delta == 0:
        raise InvalidStockQuantityError("Delta must be non-zero.")
    return _apply_stock_movement_for_variant(
        variant=variant,
        delta=delta,
        reason=reason,
        actor=actor,
        note=note or "",
        sale_channel=sale_channel or "",
    )


def reduce_stock_for_order(order) -> list:
    """
    Deduct stock for every item in a confirmed paid order.
    Actor is None (system action — no human user involved).
    Never raises — stock errors are logged and returned so the webhook
    can still return 200 and the owner can resolve discrepancies manually.
    """
    errors = []
    for item in order.items.select_related("product", "variant").all():
        if item.variant_id is None and item.product_id is None:
            continue
        try:
            if item.variant_id is not None:
                _apply_stock_movement_for_variant(
                    variant=item.variant,
                    delta=-item.quantity,
                    reason=InventoryReason.SALE,
                    actor=None,
                    note=f"Order {order.order_number}",
                    sale_channel=SaleChannel.OTHER,
                )
            else:
                _apply_stock_movement(
                    product_id=item.product_id,
                    delta=-item.quantity,
                    reason=InventoryReason.SALE,
                    actor=None,
                    note=f"Order {order.order_number}",
                    sale_channel=SaleChannel.OTHER,
                )
        except InsufficientStockError:
            msg = (
                f"Insufficient stock for '{item.title_snapshot}' "
                f"(order {order.order_number}) — manual correction needed."
            )
            logger.error(msg)
            errors.append(msg)
        except Exception as exc:
            msg = f"Unexpected error reducing stock for order {order.order_number}: {exc}"
            logger.exception(msg)
            errors.append(msg)
    return errors
