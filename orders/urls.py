from django.urls import path

from . import views

urlpatterns = [
    path("checkout/start/", views.CheckoutGatewayView.as_view(), name="checkout_start"),
    path("checkout/", views.CheckoutView.as_view(), name="checkout"),
    path("checkout/paypal/", views.PayPalCheckoutView.as_view(), name="paypal_checkout"),
    path("checkout/success/", views.CheckoutSuccessView.as_view(), name="checkout_success"),
    path("checkout/cancel/", views.CheckoutCancelView.as_view(), name="checkout_cancel"),
    path("checkout/validate-discount/", views.ValidateDiscountView.as_view(), name="validate_discount"),
    path(
        "orders/<str:order_number>/confirmation/",
        views.OrderConfirmationView.as_view(),
        name="order_confirmation",
    ),
    path("orders/lookup/", views.OrderLookupView.as_view(), name="order_lookup"),
]
