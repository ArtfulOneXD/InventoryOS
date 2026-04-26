import secrets
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.db import models

from catalog.models import Product, ProductVariant


class DiscountType(models.TextChoices):
    PERCENTAGE = "percentage", "Percentage"
    FIXED = "fixed", "Fixed Amount"


class DiscountCode(models.Model):
    code = models.CharField(max_length=50, unique=True, db_index=True)
    discount_type = models.CharField(max_length=12, choices=DiscountType.choices, default=DiscountType.PERCENTAGE)
    value = models.DecimalField(max_digits=8, decimal_places=2, help_text="10 = 10% off or $10 off depending on type")
    min_order_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    max_uses = models.PositiveIntegerField(null=True, blank=True, help_text="Leave blank for unlimited uses")
    current_uses = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return self.code

    def is_valid_for(self, subtotal=None):
        from django.utils import timezone
        if not self.is_active:
            return False, "This discount code is no longer active."
        if self.expires_at and timezone.now() > self.expires_at:
            return False, "This discount code has expired."
        if self.max_uses is not None and self.current_uses >= self.max_uses:
            return False, "This discount code has reached its usage limit."
        if subtotal is not None and subtotal < self.min_order_amount:
            return False, f"A minimum order of ${self.min_order_amount:.2f} is required."
        return True, ""

    def compute_discount(self, subtotal: Decimal) -> Decimal:
        if self.discount_type == DiscountType.PERCENTAGE:
            return min(subtotal, (subtotal * self.value / Decimal("100")).quantize(Decimal("0.01")))
        return min(subtotal, self.value)


def _generate_order_number() -> str:
    date_str = date.today().strftime("%Y%m%d")
    suffix = secrets.token_hex(2).upper()
    return f"JWL-{date_str}-{suffix}"


class OrderStatus(models.TextChoices):
    PENDING_PAYMENT = "pending_payment", "Pending Payment"
    PAID = "paid", "Paid"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"
    SHIPPED = "shipped", "Shipped"
    FULFILLED = "fulfilled", "Fulfilled"
    REFUNDED = "refunded", "Refunded"


class Order(models.Model):
    order_number = models.CharField(max_length=32, unique=True, db_index=True)
    status = models.CharField(
        max_length=20,
        choices=OrderStatus.choices,
        default=OrderStatus.PENDING_PAYMENT,
    )

    # Linked account (nullable — guest orders have no user)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="orders",
    )

    # Customer
    customer_first_name = models.CharField(max_length=100)
    customer_last_name = models.CharField(max_length=100)
    customer_email = models.EmailField()
    customer_phone = models.CharField(max_length=30, blank=True, default="")

    # Shipping
    shipping_address_line1 = models.CharField(max_length=255)
    shipping_address_line2 = models.CharField(max_length=255, blank=True, default="")
    shipping_city = models.CharField(max_length=100)
    shipping_state = models.CharField(max_length=100)
    shipping_postal_code = models.CharField(max_length=20)
    shipping_country = models.CharField(max_length=100, default="US")
    shipping_method = models.CharField(max_length=32, default="standard")
    shipping_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))

    notes = models.TextField(blank=True, default="")
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    discount_code_applied = models.CharField(max_length=50, blank=True, default="")
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    tax_rate = models.DecimalField(max_digits=6, decimal_places=4, default=Decimal("0.0000"))
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))

    # Fulfillment
    tracking_number = models.CharField(max_length=255, blank=True, default="")
    shipped_at = models.DateTimeField(null=True, blank=True)

    # Refund
    refund_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    refunded_at = models.DateTimeField(null=True, blank=True)

    # Payment
    payment_provider = models.CharField(max_length=32, default="stripe")
    provider_order_id = models.CharField(max_length=255, blank=True, null=True)
    provider_payment_id = models.CharField(max_length=255, blank=True, null=True)
    provider_checkout_url = models.URLField(max_length=1024, blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.order_number} ({self.get_status_display()})"

    def save(self, *args, **kwargs):
        if not self.order_number:
            # Retry on the rare collision.
            for _ in range(5):
                candidate = _generate_order_number()
                if not Order.objects.filter(order_number=candidate).exists():
                    self.order_number = candidate
                    break
        super().save(*args, **kwargs)

    @property
    def total(self) -> Decimal:
        return (
            self.subtotal
            - (self.discount_amount or Decimal("0.00"))
            + (self.shipping_amount or Decimal("0.00"))
            + (self.tax_amount or Decimal("0.00"))
        )

    @property
    def customer_full_name(self) -> str:
        return f"{self.customer_first_name} {self.customer_last_name}".strip()

    @property
    def shipping_method_label(self) -> str:
        domestic = (self.shipping_country or "").strip().upper() in {
            "US",
            "USA",
            "UNITED STATES",
            "UNITED STATES OF AMERICA",
        }
        if self.shipping_method == "priority":
            return "Priority Shipping" if domestic else "International Express"
        return "Standard Shipping" if domestic else "Tracked International"


class AbandonedCart(models.Model):
    """Cart captured at checkout form submission that was never converted to a paid order."""

    email = models.EmailField(db_index=True)
    cart_snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    recovery_sent_at = models.DateTimeField(null=True, blank=True)
    converted = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Abandoned cart for {self.email} at {self.created_at:%Y-%m-%d %H:%M}"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
    )
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
    )
    title_snapshot = models.CharField(max_length=255)
    price_snapshot = models.DecimalField(max_digits=12, decimal_places=2)
    quantity = models.PositiveIntegerField()
    line_total = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.title_snapshot} × {self.quantity}"
