from django.contrib import admin

from .models import Product


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("title", "sku", "slug", "status", "price", "updated_at")
    list_filter = ("status",)
    search_fields = ("title", "sku", "slug")
    prepopulated_fields = {"slug": ("title",)}
