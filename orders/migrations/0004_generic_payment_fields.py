from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0003_orderitem_variant"),
    ]

    operations = [
        migrations.RenameField(
            model_name="order",
            old_name="square_order_id",
            new_name="provider_order_id",
        ),
        migrations.RenameField(
            model_name="order",
            old_name="square_payment_id",
            new_name="provider_payment_id",
        ),
        migrations.RenameField(
            model_name="order",
            old_name="square_checkout_url",
            new_name="provider_checkout_url",
        ),
        migrations.AlterField(
            model_name="order",
            name="payment_provider",
            field=models.CharField(default="stripe", max_length=32),
        ),
    ]
