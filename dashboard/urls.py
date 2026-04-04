from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("dashboard/", views.HomeView.as_view(), name="home"),
    path("products/", views.ProductListView.as_view(), name="product_list"),
    path("products/add/", views.ProductAddView.as_view(), name="product_add"),
    path("products/<uuid:pk>/edit/", views.ProductEditView.as_view(), name="product_edit"),
    path("low-stock/", views.LowStockView.as_view(), name="low_stock"),
    path("sales/record/", views.RecordSaleView.as_view(), name="record_sale"),
    path("users/", views.UserListView.as_view(), name="user_list"),
    path("users/create/", views.UserCreateView.as_view(), name="user_create"),
    path("users/<int:pk>/toggle-active/", views.UserToggleActiveView.as_view(), name="user_toggle_active"),
    path("users/<int:pk>/toggle-staff/", views.UserToggleStaffView.as_view(), name="user_toggle_staff"),
    # Orders
    path("orders/", views.OrderListView.as_view(), name="order_list"),
    path("orders/<str:order_number>/", views.OrderDetailView.as_view(), name="order_detail"),
]
