from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

urlpatterns = [
    path("accounts/login/", views.CustomLoginView.as_view(), name="login"),
    path("accounts/logout/", LogoutView.as_view(next_page="/"), name="logout"),
    path("accounts/register/", views.RegisterView.as_view(), name="register"),
    path("accounts/register/dismiss/", views.DismissRegisterPromptView.as_view(), name="dismiss_register_prompt"),
    path("not-authorized/", views.NotAuthorizedView.as_view(), name="not_authorized"),
]
