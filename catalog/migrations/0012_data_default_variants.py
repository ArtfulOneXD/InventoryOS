from django.db import migrations


def create_default_variants(apps, schema_editor):
    """
    For every existing Product, create one default ProductVariant and link it to
    the product's InventoryItem, all InventoryLedger entries, and all ProductImages.
    """
    Product = apps.get_model("catalog", "Product")
    ProductVariant = apps.get_model("catalog", "ProductVariant")
    InventoryItem = apps.get_model("inventory", "InventoryItem")
    InventoryLedger = apps.get_model("inventory", "InventoryLedger")
    ProductImage = apps.get_model("catalog", "ProductImage")

    for product in Product.objects.all():
        sku = (product.sku or "").strip() or f"{product.id}-default"
        variant = ProductVariant.objects.create(
            product=product,
            sku=sku,
            price=product.price,
            option_label="",
            option_type="",
            is_default=True,
            is_active=True,
        )

        try:
            item = InventoryItem.objects.get(product=product)
            item.variant = variant
            item.save(update_fields=["variant"])
        except InventoryItem.DoesNotExist:
            pass

        InventoryLedger.objects.filter(product=product).update(variant=variant)
        ProductImage.objects.filter(product=product).update(variant=variant)


def reverse_default_variants(apps, schema_editor):
    """
    Remove all default variants and clear variant FKs on linked records.
    """
    ProductVariant = apps.get_model("catalog", "ProductVariant")
    InventoryItem = apps.get_model("inventory", "InventoryItem")
    InventoryLedger = apps.get_model("inventory", "InventoryLedger")
    ProductImage = apps.get_model("catalog", "ProductImage")

    InventoryItem.objects.update(variant=None)
    InventoryLedger.objects.update(variant=None)
    ProductImage.objects.update(variant=None)
    ProductVariant.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0011_productvariant_productimage_variant_fk"),
        ("inventory", "0006_add_variant_fks"),
        ("orders", "0003_orderitem_variant"),
    ]

    operations = [
        migrations.RunPython(create_default_variants, reverse_default_variants),
    ]
