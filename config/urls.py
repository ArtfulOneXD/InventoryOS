from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("users.urls")),
    path("", include("storefront.urls", namespace="storefront")),
    path("", include("orders.urls")),
    path("", include("payments.urls")),
    path("", include("dashboard.urls", namespace="dashboard")),
    path("", include("account.urls")),
]
