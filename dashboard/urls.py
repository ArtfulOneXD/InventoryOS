from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("dashboard/", views.HomeView.as_view(), name="home"),
    path("products/", views.ProductListView.as_view(), name="product_list"),
    path("products/add/", views.ProductCategorySelectView.as_view(), name="product_category_select"),
    path("products/add/<uuid:category_pk>/", views.ProductAddView.as_view(), name="product_add"),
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
    path("orders/<str:order_number>/mark-shipped/", views.OrderMarkShippedView.as_view(), name="order_mark_shipped"),
    path("orders/<str:order_number>/refund/", views.OrderIssueRefundView.as_view(), name="order_issue_refund"),
    # Analytics
    path("analytics/", views.AnalyticsView.as_view(), name="analytics"),
    # Storefront settings
    path("storefront/", views.StorefrontSettingsView.as_view(), name="storefront_settings"),
    # Product images
    path("products/<uuid:pk>/images/upload/", views.ProductImageUploadView.as_view(), name="product_image_upload"),
    path("products/<uuid:pk>/images/reorder/", views.ProductImageReorderView.as_view(), name="product_image_reorder"),
    path("products/<uuid:pk>/images/<uuid:image_id>/set-primary/", views.ProductImageSetPrimaryView.as_view(), name="product_image_set_primary"),
    path("products/<uuid:pk>/images/<uuid:image_id>/set-secondary/", views.ProductImageSetSecondaryView.as_view(), name="product_image_set_secondary"),
    path("products/<uuid:pk>/images/<uuid:image_id>/delete/", views.ProductImageDeleteView.as_view(), name="product_image_delete"),
    path("products/<uuid:pk>/images/sync/", views.ProductImageSyncView.as_view(), name="product_image_sync"),
    path("products/<uuid:pk>/images/<uuid:image_id>/add-to-listing/", views.ProductImageAddToListingView.as_view(), name="product_image_add_to_listing"),
    path("products/<uuid:pk>/images/<uuid:image_id>/remove-from-listing/", views.ProductImageRemoveFromListingView.as_view(), name="product_image_remove_from_listing"),
    path("products/<uuid:pk>/images/listing-reorder/", views.ProductImageListingReorderView.as_view(), name="product_image_listing_reorder"),
    # Variants
    path("products/<uuid:pk>/variants/add/", views.VariantAddView.as_view(), name="variant_add"),
    path("products/<uuid:pk>/variants/<uuid:variant_id>/set-default/", views.VariantSetDefaultView.as_view(), name="variant_set_default"),
    path("products/<uuid:pk>/variants/<uuid:variant_id>/update/", views.VariantUpdateView.as_view(), name="variant_update"),
    path("products/<uuid:pk>/variants/<uuid:variant_id>/delete/", views.VariantDeleteView.as_view(), name="variant_delete"),
    path("products/<uuid:pk>/variants/<uuid:variant_id>/adjust-stock/", views.VariantStockAdjustView.as_view(), name="variant_stock_adjust"),
    path("products/<uuid:pk>/images/<uuid:image_id>/assign-variant/", views.ProductImageAssignVariantView.as_view(), name="product_image_assign_variant"),
    path("products/<uuid:pk>/variants/sync-all-images/", views.VariantImageSyncAllView.as_view(), name="variant_image_sync_all"),
    path("products/<uuid:pk>/variants/<uuid:variant_id>/sync-images/", views.VariantImageSyncView.as_view(), name="variant_image_sync"),
]
