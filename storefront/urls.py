from django.urls import path

from . import views

app_name = "storefront"

urlpatterns = [
    # Public catalog
    path("", views.HomeView.as_view(), name="home"),
    path("shop/", views.ShopView.as_view(), name="shop"),
    path("shop/<slug:slug>/", views.ProductDetailView.as_view(), name="product_detail"),
    # Cart
    path("cart/", views.CartView.as_view(), name="cart"),
    path("cart/add/<uuid:product_id>/", views.AddToCartView.as_view(), name="cart_add"),
    path("cart/update/<uuid:variant_id>/", views.UpdateCartView.as_view(), name="cart_update"),
    path("cart/remove/<uuid:variant_id>/", views.RemoveFromCartView.as_view(), name="cart_remove"),
]
