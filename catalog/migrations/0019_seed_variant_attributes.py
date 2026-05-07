"""Layer 2 — seed VariantAttribute rows and backfill ProductVariant.attributes.

Seeds the canonical Color and Size vocabularies as VariantAttribute rows,
then walks every ProductVariant and attaches matching attributes by parsing
its option_label (and the parent product's color/size fallback fields).
"""

from django.db import migrations

from catalog.variant_vocab import COLOR_VOCAB, SIZE_VOCAB, SIZE_ORDER, normalize_tokens


def seed_and_backfill(apps, schema_editor):
    VariantAttribute = apps.get_model("catalog", "VariantAttribute")
    ProductVariant = apps.get_model("catalog", "ProductVariant")

    # 1. Seed canonical attribute rows.
    color_lookup: dict[str, int] = {}
    seen_colors: set[str] = set()
    for display in COLOR_VOCAB.values():
        if display in seen_colors:
            continue
        seen_colors.add(display)
        obj, _ = VariantAttribute.objects.get_or_create(
            kind="color", name=display, defaults={"display_order": 0}
        )
        color_lookup[display] = obj.pk

    size_lookup: dict[str, int] = {}
    seen_sizes: set[str] = set()
    for display in SIZE_VOCAB.values():
        if display in seen_sizes:
            continue
        seen_sizes.add(display)
        order = int(SIZE_ORDER.get(display, 99) * 10)
        obj, _ = VariantAttribute.objects.get_or_create(
            kind="size", name=display, defaults={"display_order": order}
        )
        size_lookup[display] = obj.pk

    # 2. Backfill ProductVariant.attributes from option_label / product fallbacks.
    backfilled = 0
    for variant in ProductVariant.objects.select_related("product").all():
        attr_ids: set[int] = set()

        for token in normalize_tokens(variant.option_label or "", "color"):
            if token in color_lookup:
                attr_ids.add(color_lookup[token])
        for token in normalize_tokens(variant.option_label or "", "size"):
            if token in size_lookup:
                attr_ids.add(size_lookup[token])

        # Product-level fallback (Product.color / Product.size).
        prod = variant.product
        for token in normalize_tokens(getattr(prod, "color", "") or "", "color"):
            if token in color_lookup:
                attr_ids.add(color_lookup[token])
        for token in normalize_tokens(getattr(prod, "size", "") or "", "size"):
            if token in size_lookup:
                attr_ids.add(size_lookup[token])

        if attr_ids:
            variant.attributes.set(attr_ids)
            backfilled += 1

    print(f"  seeded {len(color_lookup)} color + {len(size_lookup)} size attribute(s)")
    print(f"  attached attributes to {backfilled} of {ProductVariant.objects.count()} variant(s)")


def clear_backfill(apps, schema_editor):
    VariantAttribute = apps.get_model("catalog", "VariantAttribute")
    Through = apps.get_model("catalog", "ProductVariant").attributes.through
    Through.objects.all().delete()
    VariantAttribute.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0018_normalize_variant_options"),
    ]
    operations = [
        migrations.RunPython(seed_and_backfill, clear_backfill),
    ]
