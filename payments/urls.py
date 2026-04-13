from django.urls import path

from . import views

urlpatterns = [
    path("api/stripe/webhook/", views.StripeWebhookView.as_view(), name="stripe_webhook"),
    path("api/paypal/orders/create/", views.PayPalCreateOrderView.as_view(), name="paypal_create_order"),
    path("api/paypal/orders/capture/", views.PayPalCaptureOrderView.as_view(), name="paypal_capture_order"),
]
