import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0004_generic_payment_fields"),
        ("inventory", "0008_alter_inventoryledger_sku_snapshot_and_more"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="inventoryledger",
            name="order_id",
        ),
        migrations.AddField(
            model_name="inventoryledger",
            name="order",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="inventory_ledger_entries",
                to="orders.order",
            ),
        ),
    ]
