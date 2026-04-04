from django.db.models.signals import post_save
from django.dispatch import receiver

from inventory.models import InventoryItem

from .models import Product


@receiver(post_save, sender=Product)
def ensure_inventory_item_exists(sender, instance, **kwargs):
    InventoryItem.objects.get_or_create(product=instance)
