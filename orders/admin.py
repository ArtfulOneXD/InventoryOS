from django.contrib import admin

from .models import AbandonedCart, DiscountCode, Order, OrderItem


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ("title_snapshot", "price_snapshot", "quantity", "line_total", "product", "variant")
    can_delete = False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("order_number", "customer_full_name", "customer_email", "status", "subtotal", "discount_amount", "created_at")
    list_filter = ("status", "payment_provider")
    search_fields = ("order_number", "customer_email", "customer_first_name", "customer_last_name")
    readonly_fields = ("order_number", "created_at", "updated_at")
    inlines = [OrderItemInline]


@admin.register(DiscountCode)
class DiscountCodeAdmin(admin.ModelAdmin):
    list_display = ("code", "discount_type", "value", "current_uses", "max_uses", "is_active", "expires_at")
    list_filter = ("discount_type", "is_active")
    search_fields = ("code",)
    readonly_fields = ("current_uses", "created_at")


@admin.register(AbandonedCart)
class AbandonedCartAdmin(admin.ModelAdmin):
    list_display = ("email", "created_at", "recovery_sent_at", "converted")
    list_filter = ("converted",)
    search_fields = ("email",)
    readonly_fields = ("created_at", "recovery_sent_at", "cart_snapshot")
