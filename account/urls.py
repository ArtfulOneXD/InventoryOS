from django.urls import path

from . import views

urlpatterns = [
    path("account/", views.AccountHomeView.as_view(), name="account_home"),
    path("account/orders/", views.OrderHistoryView.as_view(), name="account_orders"),
    path("account/orders/<str:order_number>/", views.OrderDetailView.as_view(), name="account_order_detail"),
    path("account/orders/<str:order_number>/reorder/", views.OrderReorderView.as_view(), name="account_order_reorder"),
    path("account/profile/", views.ProfileView.as_view(), name="account_profile"),
    path("account/address/", views.AddressView.as_view(), name="account_address"),
]
