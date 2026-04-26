from django.db.models.signals import post_save
from django.dispatch import receiver

from inventory.models import InventoryItem

from .models import Product, ProductVariant


def _unique_variant_sku(product):
    base_sku = product.sku or f"{product.pk}-default"
    sku = base_sku
    counter = 1
    while ProductVariant.objects.filter(sku=sku).exists():
        sku = f"{base_sku}-default-{counter}"
        counter += 1
    return sku


@receiver(post_save, sender=Product)
def ensure_inventory_item_exists(sender, instance, **kwargs):
    inventory_item, _ = InventoryItem.objects.get_or_create(product=instance)

    default_variant = instance.variants.filter(is_default=True).first()
    if default_variant is None:
        default_variant = ProductVariant.objects.create(
            product=instance,
            sku=_unique_variant_sku(instance),
            price=instance.price,
            option_label="",
            option_type="",
            is_default=True,
            is_active=True,
        )
    else:
        update_fields = []
        if default_variant.price != instance.price:
            default_variant.price = instance.price
            update_fields.append("price")
        if not default_variant.option_label and default_variant.sku != instance.sku:
            sku_is_available = not ProductVariant.objects.filter(
                sku=instance.sku,
            ).exclude(pk=default_variant.pk).exists()
            if sku_is_available:
                default_variant.sku = instance.sku
                update_fields.append("sku")
        if update_fields:
            update_fields.append("updated_at")
            default_variant.save(update_fields=update_fields)

    if inventory_item.variant_id != default_variant.id:
        inventory_item.variant = default_variant
        inventory_item.save(update_fields=["variant", "updated_at"])
