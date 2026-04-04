from cloudinary.models import CloudinaryField
from django.db import models

from core.models import BaseModel


class Category(BaseModel):
    name = models.CharField(max_length=255, unique=True)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Supplier(BaseModel):
    name = models.CharField(max_length=255, unique=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    website = models.URLField(blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ProductStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    ACTIVE = "ACTIVE", "Active"
    ARCHIVED = "ARCHIVED", "Archived"


class Product(BaseModel):
    title = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    sku = models.CharField(max_length=64, unique=True, db_index=True)
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products",
        null=True,
        blank=True,
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="products",
        null=True,
        blank=True,
    )
    description = models.TextField(blank=True)
    materials = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text='Use short, consistent phrasing such as "glass beads, brass findings".',
    )
    size_details = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text='Use short, consistent phrasing such as "8 in length" or "2.5 in drop".',
    )
    image = CloudinaryField("image", blank=True, null=True, folder="Assets")
    is_one_of_a_kind = models.BooleanField(default=False)
    cost = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2)
    barcode = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(
        max_length=16,
        choices=ProductStatus.choices,
        default=ProductStatus.DRAFT,
    )

    class Meta:
        ordering = ["title"]

    def __str__(self) -> str:
        return f"{self.title} ({self.sku})"

    @property
    def is_sold_out(self) -> bool:
        """True when no units are available."""
        try:
            return self.inventory_item.quantity_available == 0
        except Exception:
            return True

    @property
    def is_low_stock(self) -> bool:
        """True when stock is above zero but at or below the low-stock threshold."""
        try:
            item = self.inventory_item
            return 0 < item.quantity_available <= item.low_stock_threshold
        except Exception:
            return False
