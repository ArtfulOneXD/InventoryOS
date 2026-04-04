from django.urls import path

from . import views

urlpatterns = [
    path("api/square/webhook/", views.SquareWebhookView.as_view(), name="square_webhook"),
]
