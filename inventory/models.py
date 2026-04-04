import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from catalog.models import Product
from core.models import BaseModel


class InventoryItem(BaseModel):
    product = models.OneToOneField(
        Product,
        on_delete=models.PROTECT,
        related_name="inventory_item",
    )
    quantity_available = models.IntegerField(default=0)
    low_stock_threshold = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_available__gte=0),
                name="inventory_item_quantity_available_gte_0",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.product.sku}: {self.quantity_available}"

    @property
    def is_low_stock(self) -> bool:
        return self.quantity_available <= self.low_stock_threshold


class InventoryReason(models.TextChoices):
    INITIAL_STOCK = "INITIAL_STOCK", "Initial stock"
    PURCHASE = "PURCHASE", "Purchase"
    SALE = "SALE", "Sale"
    RETURN = "RETURN", "Return"
    DAMAGE = "DAMAGE", "Damage"
    MANUAL_ADJUSTMENT = "MANUAL_ADJUSTMENT", "Manual adjustment"


class SaleChannel(models.TextChoices):
    IN_PERSON = "IN_PERSON", "In Person"
    ETSY = "ETSY", "Etsy"
    INSTAGRAM = "INSTAGRAM", "Instagram"
    OTHER = "OTHER", "Other"


class InventoryLedger(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="inventory_ledger_entries",
    )
    sku_snapshot = models.CharField(max_length=64)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_ledger_entries",
        null=True,
        blank=True,
    )
    reason = models.CharField(max_length=32, choices=InventoryReason.choices)
    delta = models.IntegerField()
    resulting_quantity = models.IntegerField()
    sale_channel = models.CharField(
        max_length=16,
        choices=SaleChannel.choices,
        blank=True,
        default="",
    )
    order_id = models.UUIDField(null=True, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["product", "created_at"]),
        ]
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.sku_snapshot}: {self.reason} ({self.delta})"
