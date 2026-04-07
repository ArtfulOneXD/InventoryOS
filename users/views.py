from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views import View
from django.views.generic import TemplateView

from orders.services import link_guest_orders

from .forms import RegistrationForm, StorefrontAuthForm
from .models import CustomUser

HIDE_PROMPT_SESSION_KEY = "hide_register_prompt"


class NotAuthorizedView(TemplateView):
    template_name = "users/not_authorized.html"


class CustomLoginView(LoginView):
    """
    Storefront-styled login. Redirects staff → /dashboard/, customers → /account/.
    Respects ?next= when present.
    """
    template_name = "storefront/login.html"
    form_class = StorefrontAuthForm

    def form_valid(self, form):
        response = super().form_valid(form)
        link_guest_orders(self.request.user)
        return response

    def get_default_redirect_url(self):
        from django.urls import reverse
        if self.request.user.is_staff:
            return reverse("dashboard:home")
        return reverse("account_home")


class RegisterView(View):
    template_name = "storefront/register.html"

    def get(self, request):
        if request.user.is_authenticated:
            return redirect("account_home")
        initial = {}
        if "email" in request.GET:
            initial["email"] = request.GET["email"]
        form = RegistrationForm(initial=initial)
        return render(request, self.template_name, {
            "form": form,
            "prefill_order": request.GET.get("order", ""),
        })

    def post(self, request):
        form = RegistrationForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"]
            user = CustomUser.objects.create_user(
                username=email,
                email=email,
                password=form.cleaned_data["password"],
                first_name=form.cleaned_data["first_name"],
                last_name=form.cleaned_data["last_name"],
            )
            login(request, user)
            # Link all guest orders sharing this email (includes the post-purchase prompt order).
            link_guest_orders(user)
            return redirect("account_home")
        return render(request, self.template_name, {
            "form": form,
            "prefill_order": request.POST.get("order", ""),
        })


class DismissRegisterPromptView(View):
    """POST → sets session flag to hide the post-purchase account creation prompt."""

    def post(self, request):
        request.session[HIDE_PROMPT_SESSION_KEY] = True
        return HttpResponse(status=204)
