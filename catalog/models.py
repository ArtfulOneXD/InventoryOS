from cloudinary.models import CloudinaryField
from django.core.exceptions import ValidationError
from django.db import models, transaction

from core.models import BaseModel


class Category(BaseModel):
    name = models.CharField(max_length=255, unique=True)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    image = CloudinaryField("image", blank=True, null=True, folder="Assets/Categories")
    display_order = models.PositiveSmallIntegerField(default=0, help_text="Lower numbers appear first in the category strip")

    class Meta:
        ordering = ["display_order", "name"]

    def __str__(self) -> str:
        return self.name

    def representative_image(self):
        """Fallback: primary image of the first active product in this category."""
        product = (
            self.products.filter(status="ACTIVE")
            .prefetch_related("images")
            .order_by("title")
            .first()
        )
        if product:
            return product.primary_image
        return None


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
    cloudinary_folder = models.CharField(
        max_length=500,
        blank=True,
        default="",
        help_text="Cloudinary asset_folder path for this product's images, e.g. Assets/Necklaces/Eye Necklace",
    )
    is_one_of_a_kind = models.BooleanField(default=False)
    is_featured = models.BooleanField(
        default=False,
        help_text="Pin to the top of the homepage.",
    )
    color = models.CharField(max_length=100, blank=True, default="")
    size = models.CharField(max_length=100, blank=True, default="")
    option_name = models.CharField(max_length=100, blank=True, default="")
    option_value = models.CharField(max_length=100, blank=True, default="")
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

    def get_absolute_url(self) -> str:
        from django.urls import reverse
        return reverse("storefront:product_detail", kwargs={"slug": self.slug})

    @property
    def primary_image(self):
        """
        Return the hero image for storefront display, using prefetch cache.
        Priority: listing-active primary → any listing-active → any primary → first.
        """
        imgs = list(self.images.all())
        for img in imgs:
            if img.is_primary and img.is_active_listing:
                return img
        listing = [img for img in imgs if img.is_active_listing]
        if listing:
            return min(listing, key=lambda x: (x.listing_order, x.display_order))
        for img in imgs:
            if img.is_primary:
                return img
        return imgs[0] if imgs else None

    @property
    def is_sold_out(self) -> bool:
        """True when no active sellable variant has stock."""
        variants = getattr(self, "active_variants", None)
        if variants is None:
            variants = [variant for variant in self.variants.all() if variant.is_active]
        if variants:
            return all(variant.available_stock == 0 for variant in variants)

        try:
            return self.inventory_item.quantity_available == 0
        except Exception:
            return True

    @property
    def is_low_stock(self) -> bool:
        """True when any active sellable variant is above zero but near its threshold."""
        variants = getattr(self, "active_variants", None)
        if variants is None:
            variants = [variant for variant in self.variants.all() if variant.is_active]
        if variants:
            for variant in variants:
                try:
                    item = variant.inventory_item
                except Exception:
                    continue
                if 0 < item.quantity_available <= item.low_stock_threshold:
                    return True
            return False

        try:
            item = self.inventory_item
            return 0 < item.quantity_available <= item.low_stock_threshold
        except Exception:
            return False

    @property
    def approved_reviews(self):
        prefetched = getattr(self, "_prefetched_objects_cache", {}).get("reviews")
        if prefetched is not None:
            return [review for review in prefetched if review.is_approved]
        if hasattr(self, "_approved_reviews"):
            return self._approved_reviews
        return list(self.reviews.filter(is_approved=True))

    @property
    def review_count_display(self) -> int:
        annotated = getattr(self, "review_count", None)
        if annotated is not None:
            return annotated
        return len(self.approved_reviews)

    @property
    def average_rating_display(self):
        annotated = getattr(self, "average_rating", None)
        if annotated is not None:
            return annotated
        approved = self.approved_reviews
        if not approved:
            return None
        return sum(review.rating for review in approved) / len(approved)


class VariantAttributeKind(models.TextChoices):
    COLOR = "color", "Color"
    SIZE = "size", "Size"
    STYLE = "style", "Style"
    DESIGN = "design", "Design"


class VariantAttribute(BaseModel):
    """Structured, filterable variant attribute (e.g. Color=Blue, Size=L).

    Separate from ProductVariant.option_label, which remains the human-readable
    display name shown on product detail / cart / orders. This model is the
    source of truth for storefront filtering and analytics.
    """

    kind = models.CharField(max_length=20, choices=VariantAttributeKind.choices)
    name = models.CharField(max_length=64)
    display_order = models.IntegerField(default=0)

    class Meta:
        ordering = ["kind", "display_order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["kind", "name"], name="uniq_variant_attr_kind_name"),
        ]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.name}"


class ProductVariant(BaseModel):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="variants",
    )
    sku = models.CharField(max_length=100, unique=True)
    price = models.DecimalField(max_digits=12, decimal_places=2)
    option_label = models.CharField(max_length=100, blank=True)
    option_type = models.CharField(max_length=100, blank=True)
    attributes = models.ManyToManyField(
        VariantAttribute,
        related_name="variants",
        blank=True,
    )
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_default", "option_label"]

    def __str__(self):
        if self.option_label:
            return f"{self.product.title} — {self.option_label}"
        return self.product.title

    @property
    def available_stock(self) -> int:
        try:
            return self.inventory_item.quantity_available
        except Exception:
            return 0

    @property
    def is_sold_out(self) -> bool:
        return self.available_stock == 0

    def save(self, *args, **kwargs):
        if self.is_default and self.product_id:
            with transaction.atomic():
                ProductVariant.objects.filter(
                    product_id=self.product_id,
                    is_default=True,
                ).exclude(pk=self.pk).update(is_default=False)
                super().save(*args, **kwargs)
        else:
            super().save(*args, **kwargs)


class ProductImage(BaseModel):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = CloudinaryField("image")
    is_primary = models.BooleanField(default=False)
    display_order = models.PositiveSmallIntegerField(default=0)
    alt_text = models.CharField(max_length=255, blank=True, default="")
    is_active_listing = models.BooleanField(
        default=True,
        help_text="Show this image on the storefront listing.",
    )
    listing_order = models.PositiveSmallIntegerField(default=0)
    is_secondary = models.BooleanField(
        default=False,
        help_text="Pinned as the second image in the gallery, regardless of display order.",
    )
    variant = models.ForeignKey(
        "ProductVariant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="images",
    )

    class Meta:
        ordering = ["display_order", "created_at"]

    def clean(self):
        super().clean()
        if self.product_id and self.variant_id and self.variant.product_id != self.product_id:
            raise ValidationError({
                "variant": "Assigned variant must belong to the same product as this image.",
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"Image for {self.product.title}"


class StockAlert(models.Model):
    """Customer request to be notified when a sold-out variant is restocked."""

    email = models.EmailField()
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.CASCADE,
        related_name="stock_alerts",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [["email", "variant"]]
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.email} — {self.variant}"


class Review(models.Model):
    """Customer product review, requires staff approval before display."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews")
    display_name = models.CharField(max_length=100)
    email = models.EmailField()
    rating = models.PositiveSmallIntegerField()
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_approved = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        from django.core.exceptions import ValidationError
        if not (1 <= self.rating <= 5):
            raise ValidationError({"rating": "Rating must be between 1 and 5."})

    def __str__(self) -> str:
        return f"{self.display_name} — {self.product.title} ({self.rating}★)"
