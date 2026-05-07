from django.urls import path
from django.views.generic import TemplateView

from . import views

app_name = "storefront"

urlpatterns = [
    # Public catalog
    path("", views.HomeView.as_view(), name="home"),
    path("products/more/", views.HomeMoreView.as_view(), name="home_more"),
    path("shop/", views.ShopView.as_view(), name="shop"),
    path("shop/<slug:slug>/", views.ProductDetailView.as_view(), name="product_detail"),
    # Cart
    path("cart/", views.CartView.as_view(), name="cart"),
    path("cart/add/<uuid:product_id>/", views.AddToCartView.as_view(), name="cart_add"),
    path("cart/update/<uuid:variant_id>/", views.UpdateCartView.as_view(), name="cart_update"),
    path("cart/remove/<uuid:variant_id>/", views.RemoveFromCartView.as_view(), name="cart_remove"),
    # Wishlist
    path("wishlist/", views.WishlistView.as_view(), name="wishlist"),
    path("wishlist/toggle/<uuid:variant_id>/", views.WishlistToggleView.as_view(), name="wishlist_toggle"),
    # Newsletter
    path("newsletter/subscribe/", views.NewsletterSubscribeView.as_view(), name="newsletter_subscribe"),
    # Back-in-stock alert
    path("stock-alert/<uuid:variant_id>/", views.StockAlertView.as_view(), name="stock_alert"),
    # Buy Now
    path("buy-now/<uuid:product_id>/", views.BuyNowView.as_view(), name="buy_now"),
    # Reviews
    path("shop/<slug:slug>/review/", views.ReviewSubmitView.as_view(), name="review_submit"),
    # Store info pages
    path("contact/", views.ContactView.as_view(), name="contact"),
    path("shipping-info/", TemplateView.as_view(template_name="storefront/shipping_info.html"), name="shipping_info"),
    path("returns/", TemplateView.as_view(template_name="storefront/returns.html"), name="returns"),
    path("faq/", TemplateView.as_view(template_name="storefront/faq.html"), name="faq"),
    path("our-story/", TemplateView.as_view(template_name="storefront/our_story.html"), name="our_story"),
    path("materials-care/", TemplateView.as_view(template_name="storefront/materials_care.html"), name="materials_care"),
    path("custom-orders/", TemplateView.as_view(template_name="storefront/custom_orders.html"), name="custom_orders"),
    path("privacy-policy/", TemplateView.as_view(template_name="storefront/privacy_policy.html"), name="privacy_policy"),
    path("terms/", TemplateView.as_view(template_name="storefront/terms.html"), name="terms"),
]
