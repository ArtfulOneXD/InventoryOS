import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0012_data_default_variants"),
        ("inventory", "0006_add_variant_fks"),
    ]

    operations = [
        migrations.AlterField(
            model_name="inventoryitem",
            name="product",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="inventory_item",
                to="catalog.product",
            ),
        ),
    ]
