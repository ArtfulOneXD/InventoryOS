from django.contrib import admin

from .models import InventoryItem, InventoryLedger


@admin.register(InventoryItem)
class InventoryItemAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "variant",
        "quantity_available",
        "low_stock_threshold",
        "low_stock_indicator",
        "updated_at",
    )
    list_filter = ("low_stock_threshold", "updated_at", "product__category", "product__supplier")
    search_fields = ("product__title", "product__sku", "variant__sku", "variant__option_label")
    search_help_text = "Search inventory by product title, product SKU, or variant SKU."

    @admin.display(boolean=True, description="Low stock")
    def low_stock_indicator(self, obj):
        return obj.is_low_stock


@admin.register(InventoryLedger)
class InventoryLedgerAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "sku_snapshot",
        "reason",
        "sale_channel",
        "delta",
        "resulting_quantity",
        "actor",
        "created_at",
    )
    list_filter = ("reason", "sale_channel", "created_at")
    search_fields = ("product__title", "product__sku", "sku_snapshot", "actor__username")
    search_help_text = "Search ledger entries by product title, SKU snapshot, or actor username."
    readonly_fields = (
        "id",
        "product",
        "sku_snapshot",
        "actor",
        "reason",
        "sale_channel",
        "delta",
        "resulting_quantity",
        "order_id",
        "note",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
