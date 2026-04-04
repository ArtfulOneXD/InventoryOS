from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.generic import TemplateView, View

from catalog.cloudinary_utils import upload_product_image
from catalog.models import Category, Product, ProductStatus
from inventory.exceptions import InsufficientStockError
from inventory.models import InventoryItem, InventoryLedger
from inventory.services import sell_stock
from orders.models import Order
from users.mixins import StaffRequiredMixin

from .forms import ProductForm, RecordSaleForm, UserCreateForm


# ── Helpers ──────────────────────────────────────────────────────────────────

def _unique_slug(title, exclude_pk=None):
    """Return a slug for title that doesn't collide with existing products."""
    base = slugify(title)
    slug = base
    n = 1
    while True:
        qs = Product.objects.filter(slug=slug)
        if exclude_pk:
            qs = qs.exclude(pk=exclude_pk)
        if not qs.exists():
            return slug
        slug = f"{base}-{n}"
        n += 1


# ── Dashboard home ────────────────────────────────────────────────────────────

class HomeView(StaffRequiredMixin, TemplateView):
    template_name = "dashboard/home.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)

        active_ids = Product.objects.filter(
            status=ProductStatus.ACTIVE
        ).values_list("id", flat=True)

        ctx["total_active"] = len(active_ids)

        ctx["low_stock_count"] = InventoryItem.objects.filter(
            product_id__in=active_ids,
            quantity_available__gt=0,
            quantity_available__lte=F("low_stock_threshold"),
        ).count()

        ctx["sold_out_count"] = InventoryItem.objects.filter(
            product_id__in=active_ids,
            quantity_available=0,
        ).count()

        ctx["recent_ledger"] = (
            InventoryLedger.objects
            .select_related("product", "actor")
            .order_by("-created_at")[:10]
        )

        return ctx


# ── Product list ──────────────────────────────────────────────────────────────

class ProductListView(StaffRequiredMixin, View):
    template_name = "products/list.html"

    def get(self, request):
        qs = Product.objects.select_related(
            "category", "inventory_item"
        ).order_by("title")

        search = request.GET.get("q", "").strip()
        category_filter = request.GET.get("category", "").strip()
        status_filter = request.GET.get("status", "").strip()

        if search:
            qs = qs.filter(
                Q(title__icontains=search) | Q(sku__icontains=search)
            )

        if category_filter:
            qs = qs.filter(category_id=category_filter)

        if status_filter == "sold_out":
            qs = qs.filter(
                status=ProductStatus.ACTIVE,
                inventory_item__quantity_available=0,
            )
        elif status_filter:
            qs = qs.filter(status=status_filter)

        return render(request, self.template_name, {
            "products": qs,
            "categories": Category.objects.order_by("name"),
            "search": search,
            "category_filter": category_filter,
            "status_filter": status_filter,
        })


# ── Low stock ─────────────────────────────────────────────────────────────────

class LowStockView(StaffRequiredMixin, View):
    template_name = "products/low_stock.html"

    def get(self, request):
        qs = Product.objects.filter(
            status=ProductStatus.ACTIVE,
            inventory_item__quantity_available__lte=F("inventory_item__low_stock_threshold"),
        ).select_related(
            "category", "inventory_item"
        ).order_by("inventory_item__quantity_available", "title")

        return render(request, self.template_name, {"products": qs})


# ── Record sale ───────────────────────────────────────────────────────────────

class RecordSaleView(StaffRequiredMixin, View):
    template_name = "sales/record.html"

    def get(self, request):
        form = RecordSaleForm()
        product_pk = request.GET.get("product")
        if product_pk:
            form.initial["product"] = product_pk
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        form = RecordSaleForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        product = form.cleaned_data["product"]
        quantity = form.cleaned_data["quantity"]
        sale_channel = form.cleaned_data["sale_channel"]
        note = form.cleaned_data.get("note", "")

        try:
            sell_stock(
                product_id=product.id,
                quantity=quantity,
                actor=request.user,
                note=note,
                sale_channel=sale_channel,
            )
            channel_display = dict(form.fields["sale_channel"].choices)[sale_channel]
            messages.success(
                request,
                f'Sold {quantity}× "{product.title}" via {channel_display}.',
            )
            return redirect("dashboard:record_sale")
        except InsufficientStockError:
            try:
                available = product.inventory_item.quantity_available
            except Exception:
                available = 0
            form.add_error(
                "quantity",
                f"Not enough stock — only {available} available.",
            )
            return render(request, self.template_name, {"form": form})


# ── Add product ───────────────────────────────────────────────────────────────

class ProductAddView(StaffRequiredMixin, View):
    template_name = "products/add.html"

    def get(self, request):
        return render(request, self.template_name, {"form": ProductForm()})

    def post(self, request):
        form = ProductForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        product = form.save(commit=False)
        product.slug = _unique_slug(product.title)

        image_file = form.cleaned_data.get("image_upload")
        if image_file:
            category_name = product.category.name if product.category else "Uncategorized"
            product.image = upload_product_image(image_file, category_name, product.title)

        product.save()

        # Signal creates the InventoryItem; update qty and threshold.
        item = product.inventory_item
        item.quantity_available = form.cleaned_data["quantity"]
        item.low_stock_threshold = form.cleaned_data["low_stock_threshold"]
        item.save(update_fields=["quantity_available", "low_stock_threshold", "updated_at"])

        messages.success(request, f'"{product.title}" added successfully.')
        return redirect("dashboard:product_edit", pk=product.pk)


# ── Edit product ──────────────────────────────────────────────────────────────

class ProductEditView(StaffRequiredMixin, View):
    template_name = "products/edit.html"

    def _get_product_and_item(self, pk):
        product = get_object_or_404(Product, pk=pk)
        item = product.inventory_item
        return product, item

    def get(self, request, pk):
        product, item = self._get_product_and_item(pk)
        form = ProductForm(
            instance=product,
            initial={
                "quantity": item.quantity_available,
                "low_stock_threshold": item.low_stock_threshold,
            },
        )
        return render(request, self.template_name, {"form": form, "product": product})

    def post(self, request, pk):
        product, item = self._get_product_and_item(pk)
        action = request.POST.get("_action", "save")

        # Archive / restore shortcuts — no full form validation needed.
        if action == "archive":
            product.status = ProductStatus.ARCHIVED
            product.save(update_fields=["status", "updated_at"])
            messages.success(request, f'"{product.title}" archived.')
            return redirect("dashboard:product_edit", pk=product.pk)

        if action == "restore":
            product.status = ProductStatus.DRAFT
            product.save(update_fields=["status", "updated_at"])
            messages.success(request, f'"{product.title}" restored to Draft.')
            return redirect("dashboard:product_edit", pk=product.pk)

        form = ProductForm(request.POST, request.FILES, instance=product)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form, "product": product})

        product = form.save(commit=False)
        product.slug = _unique_slug(product.title, exclude_pk=product.pk)

        image_file = form.cleaned_data.get("image_upload")
        if image_file:
            category_name = product.category.name if product.category else "Uncategorized"
            product.image = upload_product_image(image_file, category_name, product.title)

        product.save()

        item.quantity_available = form.cleaned_data["quantity"]
        item.low_stock_threshold = form.cleaned_data["low_stock_threshold"]
        item.save(update_fields=["quantity_available", "low_stock_threshold", "updated_at"])

        messages.success(request, f'"{product.title}" saved.')
        return redirect("dashboard:product_edit", pk=product.pk)


# ── User management ───────────────────────────────────────────────────────────

class UserListView(StaffRequiredMixin, View):
    template_name = "users/list.html"

    def get(self, request):
        users = get_user_model().objects.order_by("username")
        return render(request, self.template_name, {"users": users})


class UserCreateView(StaffRequiredMixin, View):
    template_name = "users/create.html"

    def get(self, request):
        return render(request, self.template_name, {"form": UserCreateForm()})

    def post(self, request):
        form = UserCreateForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})
        user = form.save()
        messages.success(request, f'User "{user.username}" created.')
        return redirect("dashboard:user_list")


class UserToggleActiveView(StaffRequiredMixin, View):
    def post(self, request, pk):
        user = get_object_or_404(get_user_model(), pk=pk)
        if user == request.user:
            messages.error(request, "You cannot change your own active status.")
            return redirect("dashboard:user_list")
        user.is_active = not user.is_active
        user.save(update_fields=["is_active"])
        verb = "activated" if user.is_active else "deactivated"
        messages.success(request, f'"{user.username}" {verb}.')
        return redirect("dashboard:user_list")


class UserToggleStaffView(StaffRequiredMixin, View):
    def post(self, request, pk):
        user = get_object_or_404(get_user_model(), pk=pk)
        if user == request.user:
            messages.error(request, "You cannot change your own staff status.")
            return redirect("dashboard:user_list")
        user.is_staff = not user.is_staff
        user.save(update_fields=["is_staff"])
        verb = "granted staff access" if user.is_staff else "removed from staff"
        messages.success(request, f'"{user.username}" {verb}.')
        return redirect("dashboard:user_list")


# ── Order management ──────────────────────────────────────────────────────────

class OrderListView(StaffRequiredMixin, View):
    template_name = "dashboard/orders/list.html"

    def get(self, request):
        orders = Order.objects.order_by("-created_at")
        return render(request, self.template_name, {"orders": orders})


class OrderDetailView(StaffRequiredMixin, View):
    template_name = "dashboard/orders/detail.html"

    def get(self, request, order_number):
        order = get_object_or_404(
            Order.objects.prefetch_related("items__product"),
            order_number=order_number,
        )
        return render(request, self.template_name, {"order": order})
