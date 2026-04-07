from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from orders.models import Order, OrderStatus

from .forms import AddressForm, ProfileForm

LOGIN_URL = "/accounts/login/"


class CustomerRequiredMixin:
    """
    Require an authenticated non-staff user.
    - Not logged in → /accounts/login/?next=<path>
    - Staff → /dashboard/
    """
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect(f"{LOGIN_URL}?next={request.path}")
        if request.user.is_staff:
            return redirect("/dashboard/")
        return super().dispatch(request, *args, **kwargs)


class AccountHomeView(CustomerRequiredMixin, View):
    template_name = "account/home.html"

    def get(self, request):
        recent_orders = (
            Order.objects.filter(user=request.user)
            .prefetch_related("items")
            .order_by("-created_at")[:3]
        )
        return render(request, self.template_name, {"recent_orders": recent_orders})


class OrderHistoryView(CustomerRequiredMixin, View):
    template_name = "account/orders.html"

    def get(self, request):
        orders = (
            Order.objects.filter(user=request.user)
            .prefetch_related("items")
            .order_by("-created_at")
        )
        return render(request, self.template_name, {"orders": orders})


class OrderDetailView(CustomerRequiredMixin, View):
    template_name = "account/order_detail.html"

    def get(self, request, order_number):
        order = get_object_or_404(
            Order.objects.prefetch_related("items__product"),
            order_number=order_number,
            user=request.user,
        )
        return render(request, self.template_name, {"order": order})


class ProfileView(CustomerRequiredMixin, View):
    template_name = "account/profile.html"

    def get(self, request):
        form = ProfileForm(user=request.user, initial={
            "first_name": request.user.first_name,
            "last_name": request.user.last_name,
            "email": request.user.email,
        })
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        form = ProfileForm(request.POST, user=request.user)
        if form.is_valid():
            user = request.user
            user.first_name = form.cleaned_data["first_name"]
            user.last_name = form.cleaned_data["last_name"]
            email = form.cleaned_data["email"]
            user.email = email
            user.username = email  # keep username = email in sync
            new_pw = form.cleaned_data.get("new_password")
            if new_pw:
                user.set_password(new_pw)
                user.save()
                update_session_auth_hash(request, user)  # stay logged in after pw change
            else:
                user.save()
            messages.success(request, "Profile updated.")
            return redirect("account_profile")
        return render(request, self.template_name, {"form": form})


class AddressView(CustomerRequiredMixin, View):
    template_name = "account/address.html"

    def _get_initial(self, request):
        user = request.user
        if user.has_saved_address():
            return {
                "address_line1": user.address_line1,
                "address_line2": user.address_line2,
                "city": user.city,
                "state": user.state,
                "postal_code": user.postal_code,
                "country": user.country,
            }
        # Pre-fill from most recent paid order
        last_order = (
            Order.objects.filter(user=user, status=OrderStatus.PAID)
            .order_by("-created_at")
            .first()
        )
        if last_order:
            return {
                "address_line1": last_order.shipping_address_line1,
                "address_line2": last_order.shipping_address_line2,
                "city": last_order.shipping_city,
                "state": last_order.shipping_state,
                "postal_code": last_order.shipping_postal_code,
                "country": last_order.shipping_country,
            }
        return {}

    def get(self, request):
        form = AddressForm(initial=self._get_initial(request))
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        form = AddressForm(request.POST)
        if form.is_valid():
            user = request.user
            user.address_line1 = form.cleaned_data["address_line1"]
            user.address_line2 = form.cleaned_data.get("address_line2", "")
            user.city = form.cleaned_data["city"]
            user.state = form.cleaned_data["state"]
            user.postal_code = form.cleaned_data["postal_code"]
            user.country = form.cleaned_data["country"]
            user.save(update_fields=[
                "address_line1", "address_line2", "city",
                "state", "postal_code", "country",
            ])
            messages.success(request, "Address saved.")
            return redirect("account_address")
        return render(request, self.template_name, {"form": form})
