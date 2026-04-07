import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0011_productvariant_productimage_variant_fk"),
        ("inventory", "0005_alter_inventoryledger_actor"),
    ]

    operations = [
        migrations.AddField(
            model_name="inventoryitem",
            name="variant",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="inventory_item",
                to="catalog.productvariant",
            ),
        ),
        migrations.AddField(
            model_name="inventoryledger",
            name="variant",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="ledger_entries",
                to="catalog.productvariant",
            ),
        ),
    ]
