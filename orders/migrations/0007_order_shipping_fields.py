from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0006_abandonedcart_order_refund_amount_order_refunded_at_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="shipping_amount",
            field=models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=10),
        ),
        migrations.AddField(
            model_name="order",
            name="shipping_method",
            field=models.CharField(default="standard", max_length=32),
        ),
    ]
