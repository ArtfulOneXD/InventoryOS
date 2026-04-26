from django.conf import settings
from django.db import models

from catalog.models import ProductVariant
from core.models import BaseModel


class NewsletterSubscriber(models.Model):
    email = models.EmailField(unique=True)
    source = models.CharField(max_length=50, default="footer", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.email


class PersistentCartItem(BaseModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="persistent_cart_items",
    )
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.CASCADE,
        related_name="persistent_cart_items",
    )
    quantity = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "variant"],
                name="storefront_persistent_cart_item_user_variant_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user} — {self.variant} × {self.quantity}"


class PersistentWishlistItem(BaseModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="persistent_wishlist_items",
    )
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.CASCADE,
        related_name="persistent_wishlist_items",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "variant"],
                name="storefront_persistent_wishlist_item_user_variant_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user} — {self.variant}"
