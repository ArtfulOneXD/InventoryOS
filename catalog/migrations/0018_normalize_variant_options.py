"""Layer 1 — normalize legacy ProductVariant.option_type / option_label strings.

This migration rewrites *only* the existing free-form text fields so they
become internally consistent. It does NOT collapse compound labels like
"blue yellow silver/gold snake head 16″" — those are treated as real,
descriptive variant names and are preserved as-is.

Reverse is intentionally a no-op: the original messy state is not worth
restoring.
"""

from django.db import migrations

# Type-field renames (case + the one "Red"-as-type misuse)
OPTION_TYPE_RENAMES = {
    "color": "Color",
    "Color": "Color",
    "size": "Size",
    "Size": "Size",
    "style": "Style",
    "Style": "Style",
    "design": "Design",
    "Design": "Design",
    "Red": "Color",  # Dragon Bracelet — value was placed in the type field
}

# Label-field case fixes (canonical Title Case for plain colors)
LABEL_CASE_FIXES = {
    "blue": "Blue", "green": "Green", "pink": "Pink", "white": "White",
    "grey": "Grey", "purple": "Purple", "red": "Red", "black": "Black",
    "yellow": "Yellow", "orange": "Orange", "gold": "Gold", "silver": "Silver",
}

# Single-token typo fixes
LABEL_TYPO_FIXES = {
    "turquise": "Turquoise",
    "Small flowes / white+red": "Small flowers / white+red",
}


def normalize(apps, schema_editor):
    ProductVariant = apps.get_model("catalog", "ProductVariant")

    updated = 0
    for variant in ProductVariant.objects.all():
        new_type = OPTION_TYPE_RENAMES.get(variant.option_type, variant.option_type)
        new_label = LABEL_CASE_FIXES.get(variant.option_label, variant.option_label)
        new_label = LABEL_TYPO_FIXES.get(new_label, new_label)
        if new_type != variant.option_type or new_label != variant.option_label:
            variant.option_type = new_type
            variant.option_label = new_label
            variant.save(update_fields=["option_type", "option_label"])
            updated += 1
    print(f"  normalized {updated} variant(s)")


def noop(apps, schema_editor):
    """Reverse intentionally does nothing — pre-cleanup state is not desirable."""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0017_variant_attributes"),
    ]
    operations = [
        migrations.RunPython(normalize, noop),
    ]
