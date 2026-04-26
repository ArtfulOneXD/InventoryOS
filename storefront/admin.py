from django.contrib import admin

from .models import NewsletterSubscriber, PersistentCartItem, PersistentWishlistItem


@admin.register(NewsletterSubscriber)
class NewsletterSubscriberAdmin(admin.ModelAdmin):
    list_display = ("email", "source", "created_at")
    search_fields = ("email",)
    readonly_fields = ("created_at",)


@admin.register(PersistentCartItem)
class PersistentCartItemAdmin(admin.ModelAdmin):
    list_display = ("user", "variant", "quantity", "updated_at")
    search_fields = ("user__email", "user__username", "variant__sku", "variant__product__title")
    readonly_fields = ("created_at", "updated_at")


@admin.register(PersistentWishlistItem)
class PersistentWishlistItemAdmin(admin.ModelAdmin):
    list_display = ("user", "variant", "created_at")
    search_fields = ("user__email", "user__username", "variant__sku", "variant__product__title")
    readonly_fields = ("created_at", "updated_at")
