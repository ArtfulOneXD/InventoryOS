from django.contrib import admin

from inventory.models import InventoryItem

from .models import (
    Category,
    Product,
    ProductImage,
    ProductVariant,
    Review,
    StockAlert,
    Supplier,
    VariantAttribute,
)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "display_order", "updated_at")
    list_editable = ("display_order",)
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "phone", "website", "updated_at")
    search_fields = ("name", "email", "phone")
    search_help_text = "Search source or maker by name, email, or phone."


@admin.register(ProductImage)
class ProductImageAdmin(admin.ModelAdmin):
    list_display = ("product", "is_primary", "display_order", "created_at")
    readonly_fields = ("product", "image", "is_primary", "display_order", "alt_text", "created_at")
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(VariantAttribute)
class VariantAttributeAdmin(admin.ModelAdmin):
    list_display = ("kind", "name", "display_order", "variant_count")
    list_filter = ("kind",)
    search_fields = ("name",)
    list_editable = ("display_order",)
    ordering = ("kind", "display_order", "name")

    @admin.display(description="Variants")
    def variant_count(self, obj):
        return obj.variants.count()


class ProductVariantInline(admin.TabularInline):
    model = ProductVariant
    extra = 0
    fields = ["sku", "price", "option_label", "option_type", "is_active", "is_default"]
    show_change_link = True


@admin.register(ProductVariant)
class ProductVariantAdmin(admin.ModelAdmin):
    list_display = ("sku", "product", "option_label", "option_type", "is_active", "is_default")
    list_filter = ("is_active", "is_default", "attributes__kind")
    search_fields = ("sku", "option_label", "product__title")
    filter_horizontal = ("attributes",)
    autocomplete_fields = ("product",)


class InventoryItemInline(admin.StackedInline):
    model = InventoryItem
    extra = 0
    max_num = 1
    can_delete = False
    verbose_name_plural = "Inventory"


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    inlines = [InventoryItemInline, ProductVariantInline]
    list_select_related = ("category", "supplier")
    list_display = (
        "title",
        "sku",
        "status",
        "category",
        "supplier",
        "is_featured",
        "is_one_of_a_kind",
        "quantity_available",
        "low_stock_threshold",
        "low_stock_indicator",
        "cost",
        "price",
    )
    list_editable = ("is_featured",)
    list_filter = ("status", "category", "supplier", "is_featured", "is_one_of_a_kind")
    search_fields = (
        "title",
        "sku",
        "barcode",
        "category__name",
        "supplier__name",
        "materials",
        "size_details",
    )
    search_help_text = "Search by title, SKU, barcode, category, source/maker, materials, or size details."
    prepopulated_fields = {"slug": ("title",)}

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("inventory_item")

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if "supplier" in form.base_fields:
            form.base_fields["supplier"].help_text = "Optional source, artisan, maker, or vendor source."
        return form

    def _get_inventory_item(self, obj):
        try:
            return obj.inventory_item
        except InventoryItem.DoesNotExist:
            return None

    @admin.display(description="Qty")
    def quantity_available(self, obj):
        inventory_item = self._get_inventory_item(obj)
        return inventory_item.quantity_available if inventory_item else "-"

    @admin.display(description="Low stock at")
    def low_stock_threshold(self, obj):
        inventory_item = self._get_inventory_item(obj)
        return inventory_item.low_stock_threshold if inventory_item else "-"

    @admin.display(boolean=True, description="Low stock")
    def low_stock_indicator(self, obj):
        inventory_item = self._get_inventory_item(obj)
        return inventory_item.is_low_stock if inventory_item else False


@admin.register(StockAlert)
class StockAlertAdmin(admin.ModelAdmin):
    list_display = ("email", "variant", "created_at", "notified_at")
    list_filter = ("notified_at",)
    search_fields = ("email", "variant__sku", "variant__product__title")
    readonly_fields = ("created_at", "notified_at")


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("display_name", "product", "rating", "is_approved", "created_at")
    list_filter = ("is_approved", "rating")
    search_fields = ("display_name", "email", "product__title", "body")
    readonly_fields = ("created_at",)
    actions = ["approve_reviews"]

    @admin.action(description="Approve selected reviews")
    def approve_reviews(self, request, queryset):
        updated = queryset.update(is_approved=True)
        self.message_user(request, f"{updated} review(s) approved.")
