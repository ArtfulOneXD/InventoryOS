import uuid

from django.db import models


class BaseModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SiteSettings(models.Model):
    """Singleton — only one row ever exists. Use SiteSettings.load() to access."""

    # ── Announcement banner ──────────────────────────────────────────────────
    banner_enabled = models.BooleanField(default=True)
    banner_text = models.CharField(
        max_length=200,
        default="Free Shipping on Orders Over $95",
    )
    banner_color = models.CharField(
        max_length=20,
        default="#e8a0a0",
        help_text="CSS color value, e.g. #e8a0a0",
    )
    banner_text_color = models.CharField(
        max_length=20,
        default="#ffffff",
        help_text="CSS color value, e.g. #ffffff",
    )

    # ── Hero section ─────────────────────────────────────────────────────────
    hero_heading = models.CharField(
        max_length=200,
        default="Made with love,\nworn with joy",
    )
    hero_subtext = models.TextField(
        default="Each piece is crafted by hand, one at a time. Browse our collection of unique jewelry made to be treasured.",
    )
    hero_cta_text = models.CharField(max_length=100, default="Shop the Collection")
    hero_bg_image = models.ImageField(
        upload_to="site/hero/",
        blank=True,
        null=True,
        help_text="Recommended: at least 1600×900 px, .webp or .jpg",
    )
    hero_overlay_opacity = models.FloatField(
        default=0.38,
        help_text="0 = no overlay (full image), 1 = fully black",
    )

    # ── Homepage ─────────────────────────────────────────────────────────────
    home_page_size = models.PositiveIntegerField(
        default=12,
        help_text="Products per page on the homepage",
    )
    home_max_custom_orders = models.PositiveIntegerField(
        default=3,
        help_text="Maximum custom-order products shown on the homepage",
    )

    class Meta:
        verbose_name = "Site settings"
        verbose_name_plural = "Site settings"

    def __str__(self):
        return "Site Settings"

    @classmethod
    def load(cls) -> "SiteSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
