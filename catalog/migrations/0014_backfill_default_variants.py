from django.db import migrations


def _unique_variant_sku(ProductVariant, base_sku):
    sku = base_sku
    counter = 1
    while ProductVariant.objects.filter(sku=sku).exists():
        sku = f"{base_sku}-default-{counter}"
        counter += 1
    return sku


def backfill_default_variants(apps, schema_editor):
    Product = apps.get_model("catalog", "Product")
    ProductVariant = apps.get_model("catalog", "ProductVariant")
    InventoryItem = apps.get_model("inventory", "InventoryItem")

    for product in Product.objects.all():
        default_variant = ProductVariant.objects.filter(
            product=product,
            is_default=True,
        ).first()

        if default_variant is None:
            base_sku = (product.sku or f"{product.pk}-default").strip()
            default_variant = ProductVariant.objects.create(
                product=product,
                sku=_unique_variant_sku(ProductVariant, base_sku),
                price=product.price,
                option_label="",
                option_type="",
                is_active=True,
                is_default=True,
            )

        inventory_item, _ = InventoryItem.objects.get_or_create(product=product)
        if inventory_item.variant_id is None:
            inventory_item.variant = default_variant
            inventory_item.save(update_fields=["variant"])


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0013_alter_productvariant_price"),
        ("inventory", "0008_alter_inventoryledger_sku_snapshot_and_more"),
    ]

    operations = [
        migrations.RunPython(backfill_default_variants, migrations.RunPython.noop),
    ]
