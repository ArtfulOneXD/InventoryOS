from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Prefetch, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.generic import TemplateView, View

from catalog.cloudinary_utils import upload_product_image
from catalog.image_services import (
    add_product_image,
    add_to_listing,
    cloudinary_folder_has_images,
    delete_product_image,
    ensure_variant_cloudinary_folder,
    list_variant_cloudinary_folders,
    remove_from_listing,
    reorder_images,
    reorder_listing_images,
    set_primary_image,
    set_secondary_image,
    sync_images_from_cloudinary,
    sync_variant_images_from_cloudinary,
)
from catalog.models import Category, Product, ProductImage, ProductStatus, ProductVariant
from inventory.exceptions import InsufficientStockError, InvalidStockQuantityError
from inventory.models import InventoryItem, InventoryLedger
from inventory.services import adjust_stock_variant, sell_stock_variant
from orders.models import Order, OrderItem, OrderStatus
from users.mixins import StaffRequiredMixin

from .forms import ProductForm, RecordSaleForm, UserCreateForm, VariantForm, VariantStockAdjustmentForm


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


VARIANT_SKU_SUFFIX_MAP = {
    "BLACK": "BLK",
    "BLUE": "BLU",
    "GOLD": "GLD",
    "GOLDEN": "GLD",
    "GREEN": "GRN",
    "GREY": "GRY",
    "GRAY": "GRY",
    "METALLIC": "MET",
    "ORANGE-GREY": "ORG-GRY",
    "ORANGE-GRAY": "ORG-GRY",
    "PEACOCK-BLUE": "PCK-BLU",
    "RED": "RED",
    "RED-GREY": "RED-GRY",
    "RED-GRAY": "RED-GRY",
    "WHITE": "WHT",
}

VARIANT_SKU_SUFFIX_ALIASES = set(VARIANT_SKU_SUFFIX_MAP) | set(VARIANT_SKU_SUFFIX_MAP.values()) | {
    "ORANGE-GRY",
    "PEACOCK-BLU",
    "RED-GRY",
}


def _variant_sku_base(product):
    sku = product.sku or slugify(product.title).upper()
    upper_sku = sku.upper()
    for suffix in sorted(VARIANT_SKU_SUFFIX_ALIASES, key=len, reverse=True):
        marker = f"-{suffix}"
        if upper_sku.endswith(marker) and len(upper_sku) > len(marker):
            return sku[: -len(marker)]
    return sku


def _variant_sku_suffix(label):
    suffix = slugify(label).upper()
    return VARIANT_SKU_SUFFIX_MAP.get(suffix, suffix)


def _unique_variant_sku(product, label):
    suffix = _variant_sku_suffix(label)
    base = _variant_sku_base(product)
    sku = f"{base}-{suffix}" if suffix else base
    candidate = sku
    n = 1
    while ProductVariant.objects.filter(sku=candidate).exists():
        candidate = f"{sku}-{n}"
        n += 1
    return candidate


def _active_variant_queryset():
    return ProductVariant.objects.filter(is_active=True).select_related("inventory_item")


def _variant_stock_rows(product):
    variants = getattr(product, "active_variants", None)
    if variants is None:
        variants = product.variants.filter(is_active=True).select_related("inventory_item")

    rows = []
    for variant in variants:
        try:
            item = variant.inventory_item
            qty = item.quantity_available
            threshold = item.low_stock_threshold
        except Exception:
            qty = 0
            threshold = 0
        rows.append({
            "label": variant.option_label or "default",
            "sku": variant.sku,
            "qty": qty,
            "is_sold_out": qty == 0,
            "is_low_stock": 0 < qty <= threshold,
        })
    return rows


def _attach_variant_stock_summary(products):
    for product in products:
        rows = _variant_stock_rows(product)
        product.variant_stock_summary = rows
        product.variant_stock_total = sum(row["qty"] for row in rows)
        product.has_variant_low_stock = any(row["is_low_stock"] for row in rows)
        product.has_variant_sold_out = any(row["is_sold_out"] for row in rows)
        product.all_variants_sold_out = bool(rows) and all(row["is_sold_out"] for row in rows)
    return products


def _product_uses_variant_stock(product):
    return product.variants.exclude(option_label="").exists()


# ── Dashboard home ────────────────────────────────────────────────────────────

class HomeView(StaffRequiredMixin, TemplateView):
    template_name = "dashboard/home.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)

        active_ids = Product.objects.filter(
            status=ProductStatus.ACTIVE
        ).values_list("id", flat=True)

        ctx["total_active"] = len(active_ids)

        active_variant_items = InventoryItem.objects.filter(
            variant__product_id__in=active_ids,
            variant__is_active=True,
        )

        ctx["low_stock_count"] = active_variant_items.filter(
            quantity_available__gt=0,
            quantity_available__lte=F("low_stock_threshold"),
        ).count()

        ctx["sold_out_count"] = active_variant_items.filter(
            quantity_available=0,
        ).count()

        ctx["recent_ledger"] = (
            InventoryLedger.objects
            .select_related("product", "actor")
            .order_by("-created_at")[:10]
        )

        now = timezone.now()
        ctx["revenue_this_month"] = (
            Order.objects.filter(
                status=OrderStatus.PAID,
                created_at__year=now.year,
                created_at__month=now.month,
            ).aggregate(total=Sum("subtotal"))["total"] or Decimal("0.00")
        )

        ctx["recent_orders"] = (
            Order.objects.order_by("-created_at")[:5]
        )

        return ctx


# ── Product list ──────────────────────────────────────────────────────────────

class ProductListView(StaffRequiredMixin, View):
    template_name = "products/list.html"
    paginate_by = 50

    def get(self, request):
        qs = Product.objects.select_related(
            "category"
        ).prefetch_related(
            Prefetch("variants", queryset=_active_variant_queryset(), to_attr="active_variants")
        ).order_by("title")

        search = request.GET.get("q", "").strip()
        category_filter = request.GET.get("category", "").strip()
        status_filter = request.GET.get("status", "").strip()

        if search:
            qs = qs.filter(
                Q(title__icontains=search)
                | Q(sku__icontains=search)
                | Q(variants__sku__icontains=search)
                | Q(variants__option_label__icontains=search)
            ).distinct()

        if category_filter:
            qs = qs.filter(category_id=category_filter)

        if status_filter and status_filter not in {"sold_out", "low_stock"}:
            qs = qs.filter(status=status_filter)

        products = _attach_variant_stock_summary(list(qs))
        if status_filter == "sold_out":
            products = [
                product for product in products
                if product.status == ProductStatus.ACTIVE and product.all_variants_sold_out
            ]
        elif status_filter == "low_stock":
            products = [
                product for product in products
                if product.status == ProductStatus.ACTIVE and product.has_variant_low_stock
            ]

        total_products = len(products)
        paginator = Paginator(products, self.paginate_by)
        page_obj = paginator.get_page(request.GET.get("page"))

        query_params = request.GET.copy()
        query_params.pop("page", None)
        preserved_query = query_params.urlencode()

        return render(request, self.template_name, {
            "products": page_obj.object_list,
            "page_obj": page_obj,
            "paginator": paginator,
            "total_products": total_products,
            "preserved_query": preserved_query,
            "categories": Category.objects.order_by("name"),
            "search": search,
            "category_filter": category_filter,
            "status_filter": status_filter,
        })


# ── Low stock ─────────────────────────────────────────────────────────────────

class LowStockView(StaffRequiredMixin, View):
    template_name = "products/low_stock.html"

    def get(self, request):
        return redirect(f"{reverse('dashboard:product_list')}?status=low_stock")


# ── Record sale ───────────────────────────────────────────────────────────────

class RecordSaleView(StaffRequiredMixin, View):
    template_name = "sales/record.html"

    def get(self, request):
        form = RecordSaleForm()
        product_pk = request.GET.get("product")
        if product_pk:
            default_variant = (
                ProductVariant.objects.filter(
                    product_id=product_pk,
                    product__status=ProductStatus.ACTIVE,
                    is_active=True,
                )
                .order_by("-is_default", "option_label")
                .first()
            )
            if default_variant:
                form.initial["variant"] = default_variant.pk
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        form = RecordSaleForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        variant = form.cleaned_data["variant"]
        quantity = form.cleaned_data["quantity"]
        sale_channel = form.cleaned_data["sale_channel"]
        note = form.cleaned_data.get("note", "")

        try:
            sell_stock_variant(
                variant=variant,
                quantity=quantity,
                actor=request.user,
                note=note,
                sale_channel=sale_channel,
            )
            channel_display = dict(form.fields["sale_channel"].choices)[sale_channel]
            item_name = variant.product.title
            if variant.option_label:
                item_name = f"{item_name} — {variant.option_label}"
            messages.success(
                request,
                f'Sold {quantity}× "{item_name}" via {channel_display}.',
            )
            return redirect("dashboard:record_sale")
        except InsufficientStockError:
            try:
                available = variant.inventory_item.quantity_available
            except Exception:
                available = 0
            form.add_error(
                "quantity",
                f"Not enough stock — only {available} available.",
            )
            return render(request, self.template_name, {"form": form})


# ── Add product — step 1: category picker ────────────────────────────────────

class ProductCategorySelectView(StaffRequiredMixin, View):
    template_name = "products/add_step1.html"

    def get(self, request):
        return render(request, self.template_name, {
            "categories": Category.objects.order_by("name"),
        })

    def post(self, request):
        # Existing category selected via card button.
        category_id = request.POST.get("category_id", "").strip()
        if category_id:
            category = get_object_or_404(Category, pk=category_id)
            return redirect("dashboard:product_add", category_pk=category.pk)

        # New category typed in the text input.
        new_name = request.POST.get("new_category_name", "").strip()
        if new_name:
            slug = slugify(new_name)
            # Make slug unique.
            base_slug = slug
            n = 1
            while Category.objects.filter(slug=slug).exists():
                slug = f"{base_slug}-{n}"
                n += 1
            category, created = Category.objects.get_or_create(
                name__iexact=new_name,
                defaults={"name": new_name, "slug": slug},
            )
            return redirect("dashboard:product_add", category_pk=category.pk)

        messages.error(request, "Please select a category or enter a new one.")
        return render(request, self.template_name, {
            "categories": Category.objects.order_by("name"),
        })


# ── Add product — step 2: product details ─────────────────────────────────────

class ProductAddView(StaffRequiredMixin, View):
    template_name = "products/add.html"

    def get(self, request, category_pk):
        category = get_object_or_404(Category, pk=category_pk)
        form = ProductForm(initial={"category": category})
        return render(request, self.template_name, {"form": form, "category": category})

    def post(self, request, category_pk):
        category = get_object_or_404(Category, pk=category_pk)
        form = ProductForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form, "category": category})

        product = form.save(commit=False)
        product.slug = _unique_slug(product.title)
        # Ensure category is always the one chosen in step 1.
        product.category = category

        image_file = form.cleaned_data.get("image_upload")
        if image_file:
            product.image = upload_product_image(image_file, category.name, product.title)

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
        uses_variant_stock = _product_uses_variant_stock(product)
        form = ProductForm(
            instance=product,
            include_inventory=not uses_variant_stock,
            initial={
                "quantity": item.quantity_available,
                "low_stock_threshold": item.low_stock_threshold,
            },
        )
        variants = product.variants.select_related("inventory_item").order_by("-is_default", "option_label")
        return render(request, self.template_name, {
            "form": form,
            "product": product,
            "variants": variants,
            "variant_form": VariantForm(),
            "uses_variant_stock": uses_variant_stock,
            "gallery_images": product.images.select_related("variant").order_by("display_order", "created_at"),
            "listing_images": product.images.select_related("variant").filter(is_active_listing=True).order_by("listing_order", "created_at"),
        })

    def post(self, request, pk):
        product, item = self._get_product_and_item(pk)
        action = request.POST.get("_action", "save")
        uses_variant_stock = _product_uses_variant_stock(product)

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

        form = ProductForm(
            request.POST,
            request.FILES,
            instance=product,
            include_inventory=not uses_variant_stock,
        )
        if not form.is_valid():
            variants = product.variants.select_related("inventory_item").order_by("-is_default", "option_label")
            return render(request, self.template_name, {
                "form": form,
                "product": product,
                "variants": variants,
                "variant_form": VariantForm(),
                "uses_variant_stock": uses_variant_stock,
                "gallery_images": product.images.select_related("variant").order_by("display_order", "created_at"),
                "listing_images": product.images.select_related("variant").filter(is_active_listing=True).order_by("listing_order", "created_at"),
            })

        product = form.save(commit=False)
        product.slug = _unique_slug(product.title, exclude_pk=product.pk)

        image_file = form.cleaned_data.get("image_upload")
        if image_file:
            category_name = product.category.name if product.category else "Uncategorized"
            product.image = upload_product_image(image_file, category_name, product.title)

        product.save()

        if not uses_variant_stock:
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


# ── Product image management ──────────────────────────────────────────────────

class ProductImageUploadView(StaffRequiredMixin, View):
    def post(self, request, pk):
        product = get_object_or_404(Product, pk=pk)
        files = request.FILES.getlist("images")
        if not files:
            messages.warning(request, "No files selected.")
            return redirect("dashboard:product_edit", pk=pk)

        uploaded = 0
        errors = []
        for f in files:
            try:
                add_product_image(product, f)
                uploaded += 1
            except Exception as exc:
                errors.append(f"{f.name}: {exc}")

        if uploaded:
            messages.success(request, f"{uploaded} image{'s' if uploaded != 1 else ''} uploaded.")
        for err in errors:
            messages.error(request, f"Upload failed — {err}")

        return redirect("dashboard:product_edit", pk=pk)


class ProductImageSetPrimaryView(StaffRequiredMixin, View):
    def post(self, request, pk, image_id):
        product = get_object_or_404(Product, pk=pk)
        try:
            set_primary_image(image_id, product)
            messages.success(request, "Primary image updated.")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("dashboard:product_edit", pk=pk)


class ProductImageSetSecondaryView(StaffRequiredMixin, View):
    def post(self, request, pk, image_id):
        product = get_object_or_404(Product, pk=pk)
        try:
            set_secondary_image(image_id, product)
            messages.success(request, "Secondary image updated.")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("dashboard:product_edit", pk=pk)


class ProductImageDeleteView(StaffRequiredMixin, View):
    def post(self, request, pk, image_id):
        product = get_object_or_404(Product, pk=pk)
        try:
            delete_product_image(image_id, product)
            messages.success(request, "Image deleted.")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("dashboard:product_edit", pk=pk)


class ProductImageReorderView(StaffRequiredMixin, View):
    def post(self, request, pk):
        product = get_object_or_404(Product, pk=pk)
        order_str = request.POST.get("order", "").strip()
        if not order_str:
            return redirect("dashboard:product_edit", pk=pk)

        ordered_ids = [oid.strip() for oid in order_str.split(",") if oid.strip()]
        try:
            reorder_images(product, ordered_ids)
            messages.success(request, "Image order saved.")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("dashboard:product_edit", pk=pk)


class ProductImageAddToListingView(StaffRequiredMixin, View):
    def post(self, request, pk, image_id):
        product = get_object_or_404(Product, pk=pk)
        try:
            add_to_listing(image_id, product)
            messages.success(request, "Image added to listing.")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("dashboard:product_edit", pk=pk)


class ProductImageRemoveFromListingView(StaffRequiredMixin, View):
    def post(self, request, pk, image_id):
        product = get_object_or_404(Product, pk=pk)
        try:
            remove_from_listing(image_id, product)
            messages.success(request, "Image removed from listing.")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("dashboard:product_edit", pk=pk)


class ProductImageListingReorderView(StaffRequiredMixin, View):
    def post(self, request, pk):
        product = get_object_or_404(Product, pk=pk)
        order_str = request.POST.get("order", "").strip()
        if not order_str:
            return redirect("dashboard:product_edit", pk=pk)
        ordered_ids = [oid.strip() for oid in order_str.split(",") if oid.strip()]
        try:
            reorder_listing_images(product, ordered_ids)
            messages.success(request, "Listing order saved.")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("dashboard:product_edit", pk=pk)


class ProductImageSyncView(StaffRequiredMixin, View):
    def post(self, request, pk):
        product = get_object_or_404(Product, pk=pk)
        try:
            result = sync_images_from_cloudinary(product)
            n = result["imported"]
            s = result["skipped"]
            folder = result["folder"]
            if n:
                detail = f" ({s} already existed)" if s else ""
                messages.success(
                    request,
                    f"Synced {n} image{'s' if n != 1 else ''} from '{folder}'.{detail}",
                )
            else:
                detail = f" ({s} already synced)" if s else ""
                messages.info(request, f"No new images found in '{folder}'.{detail}")
        except Exception as exc:
            messages.error(request, f"Sync failed: {exc}")
        return redirect("dashboard:product_edit", pk=pk)


# ── Variant management ────────────────────────────────────────────────────────

class VariantAddView(StaffRequiredMixin, View):
    def post(self, request, pk):
        product = get_object_or_404(Product, pk=pk)
        form = VariantForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Please correct the errors below.")
            variants = product.variants.select_related("inventory_item").order_by("-is_default", "option_label")
            uses_variant_stock = _product_uses_variant_stock(product)
            try:
                item = product.inventory_item
                qty = item.quantity_available
                threshold = item.low_stock_threshold
            except Exception:
                qty = 0
                threshold = 0
            return render(request, "products/edit.html", {
                "form": ProductForm(
                    instance=product,
                    include_inventory=not uses_variant_stock,
                    initial={"quantity": qty, "low_stock_threshold": threshold},
                ),
                "product": product,
                "variants": variants,
                "variant_form": form,
                "uses_variant_stock": uses_variant_stock,
                "gallery_images": product.images.select_related("variant").order_by("display_order", "created_at"),
                "listing_images": product.images.select_related("variant").filter(is_active_listing=True).order_by("listing_order", "created_at"),
            })

        variant = form.save(commit=False)
        variant.product = product
        variant.save()

        # Create InventoryItem for this variant
        initial_stock = form.cleaned_data.get("initial_stock", 0)
        InventoryItem.objects.create(
            variant=variant,
            quantity_available=initial_stock,
            low_stock_threshold=0,
        )

        try:
            folder = ensure_variant_cloudinary_folder(product, variant)
        except Exception as exc:
            messages.warning(request, f'Variant added, but Cloudinary folder could not be created: {exc}')
        else:
            if folder:
                messages.success(request, f'Variant "{variant.option_label or variant.sku}" added. Cloudinary folder ready: {folder}')
            else:
                messages.success(request, f'Variant "{variant.option_label or variant.sku}" added.')
        return redirect("dashboard:product_edit", pk=pk)


class VariantSetDefaultView(StaffRequiredMixin, View):
    def post(self, request, pk, variant_id):
        product = get_object_or_404(Product, pk=pk)
        variant = get_object_or_404(ProductVariant, pk=variant_id, product=product)
        with transaction.atomic():
            variant.is_default = True
            variant.save()  # ProductVariant.save() clears other defaults automatically

            parent_inventory_item = InventoryItem.objects.filter(product=product).first()
            if parent_inventory_item and parent_inventory_item.variant_id != variant.id:
                parent_inventory_item.variant = variant
                parent_inventory_item.save(update_fields=["variant", "updated_at"])
        messages.success(request, f'"{variant.option_label or variant.sku}" set as default variant.')
        return redirect("dashboard:product_edit", pk=pk)


class VariantUpdateView(StaffRequiredMixin, View):
    def post(self, request, pk, variant_id):
        product = get_object_or_404(Product, pk=pk)
        variant = get_object_or_404(ProductVariant, pk=variant_id, product=product)
        # Use only the model fields — initial_stock is only relevant on creation.
        data = request.POST.copy()
        data.setdefault("initial_stock", "0")
        form = VariantForm(data, instance=variant)
        if not form.is_valid():
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{field}: {error}")
            return redirect("dashboard:product_edit", pk=pk)
        variant = form.save()
        try:
            folder = ensure_variant_cloudinary_folder(product, variant)
        except Exception as exc:
            messages.warning(request, f'Variant updated, but Cloudinary folder could not be created: {exc}')
        else:
            if folder:
                messages.success(request, f'Variant "{variant.option_label or variant.sku}" updated. Cloudinary folder ready: {folder}')
            else:
                messages.success(request, f'Variant "{variant.option_label or variant.sku}" updated.')
        return redirect("dashboard:product_edit", pk=pk)


class VariantDeleteView(StaffRequiredMixin, View):
    def post(self, request, pk, variant_id):
        product = get_object_or_404(Product, pk=pk)
        variant = get_object_or_404(ProductVariant, pk=variant_id, product=product)
        label = variant.option_label or variant.sku

        other_variants = product.variants.exclude(pk=variant.pk)
        if not other_variants.exists():
            messages.error(
                request,
                f'"{label}" is the only variant on this product. Keep at least one variant attached to every product.',
            )
            return redirect("dashboard:product_edit", pk=pk)
        if variant.is_default and other_variants.exists():
            messages.error(
                request,
                f'"{label}" is the default variant. Set another variant as default before removing it.',
            )
            return redirect("dashboard:product_edit", pk=pk)

        with transaction.atomic():
            parent_inventory_item = InventoryItem.objects.filter(
                product=product,
                variant=variant,
            ).first()
            if parent_inventory_item:
                parent_inventory_item.variant = None
                parent_inventory_item.save(update_fields=["variant", "updated_at"])

            variant.delete()
            messages.success(request, f'Variant "{label}" removed.')

        return redirect("dashboard:product_edit", pk=pk)


class VariantStockAdjustView(StaffRequiredMixin, View):
    def post(self, request, pk, variant_id):
        product = get_object_or_404(Product, pk=pk)
        variant = get_object_or_404(ProductVariant, pk=variant_id, product=product)
        form = VariantStockAdjustmentForm(request.POST)

        if not form.is_valid():
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{field}: {error}")
            return redirect("dashboard:product_edit", pk=pk)

        try:
            inventory_item = adjust_stock_variant(
                variant=variant,
                delta=form.cleaned_data["delta"],
                reason=form.cleaned_data["reason"],
                actor=request.user,
                note=form.cleaned_data.get("note", ""),
            )
        except InsufficientStockError:
            messages.error(
                request,
                f'Not enough stock for "{variant.option_label or variant.sku}".',
            )
        except InvalidStockQuantityError as exc:
            messages.error(request, str(exc))
        else:
            delta = form.cleaned_data["delta"]
            label = variant.option_label or variant.sku
            messages.success(
                request,
                f'Stock updated for "{label}" ({delta:+d}). New stock: {inventory_item.quantity_available}.',
            )

        return redirect("dashboard:product_edit", pk=pk)


class ProductImageAssignVariantView(StaffRequiredMixin, View):
    def post(self, request, pk, image_id):
        product = get_object_or_404(Product, pk=pk)
        img = get_object_or_404(ProductImage, pk=image_id, product=product)
        variant_id = request.POST.get("variant_id", "").strip()
        if variant_id:
            variant = get_object_or_404(ProductVariant, pk=variant_id, product=product)
            img.variant = variant
        else:
            img.variant = None
        img.save(update_fields=["variant"])
        messages.success(request, "Image variant assignment updated.")
        return redirect("dashboard:product_edit", pk=pk)


class VariantImageSyncView(StaffRequiredMixin, View):
    def post(self, request, pk, variant_id):
        product = get_object_or_404(Product, pk=pk)
        variant = get_object_or_404(ProductVariant, pk=variant_id, product=product)
        folder = request.POST.get("folder", "").strip()
        if not folder:
            messages.warning(request, "No folder path specified.")
            return redirect("dashboard:product_edit", pk=pk)
        try:
            result = sync_variant_images_from_cloudinary(product, variant, folder)
            n = result["imported"]
            s = result["skipped"]
            label = variant.option_label or variant.sku
            if n:
                detail = f" ({s} already existed)" if s else ""
                messages.success(
                    request,
                    f"Synced {n} image{'s' if n != 1 else ''} for '{label}' from '{folder}'.{detail}",
                )
            else:
                detail = f" ({s} already synced)" if s else ""
                messages.info(request, f"No new images found in '{folder}'.{detail}")
        except Exception as exc:
            messages.error(request, f"Sync failed: {exc}")
        return redirect("dashboard:product_edit", pk=pk)


class VariantImageSyncAllView(StaffRequiredMixin, View):
    def post(self, request, pk):
        product = get_object_or_404(Product, pk=pk)

        try:
            folders = list_variant_cloudinary_folders(product)
        except Exception as exc:
            messages.error(request, f"Cloudinary folder lookup failed: {exc}")
            return redirect("dashboard:product_edit", pk=pk)

        if not folders:
            messages.info(
                request,
                f"No color folders found under '{product.cloudinary_folder}'.",
            )
            return redirect("dashboard:product_edit", pk=pk)

        created_variants = 0
        imported_images = 0
        skipped_images = 0
        skipped_empty_folders = []
        synced_labels = []
        errors = []

        for folder in folders:
            label = folder["name"]
            variant = product.variants.filter(option_label__iexact=label).first()
            if variant is None:
                try:
                    has_images = cloudinary_folder_has_images(folder["path"])
                except Exception as exc:
                    errors.append(f"{label}: {exc}")
                    continue
                if not has_images:
                    skipped_empty_folders.append(label)
                    continue

                variant = ProductVariant.objects.create(
                    product=product,
                    sku=_unique_variant_sku(product, label),
                    price=product.price,
                    option_type="Color",
                    option_label=label,
                    is_active=True,
                    is_default=False,
                )
                InventoryItem.objects.get_or_create(
                    variant=variant,
                    defaults={
                        "quantity_available": 0,
                        "low_stock_threshold": 0,
                    },
                )
                created_variants += 1

            try:
                result = sync_variant_images_from_cloudinary(
                    product=product,
                    variant=variant,
                    folder=folder["path"],
                )
            except Exception as exc:
                errors.append(f"{label}: {exc}")
                continue

            imported_images += result["imported"]
            skipped_images += result["skipped"]
            synced_labels.append(label)

        if synced_labels:
            messages.success(
                request,
                (
                    f"Synced {len(synced_labels)} variant folder(s): {', '.join(synced_labels)}. "
                    f"Created {created_variants} variant(s), imported {imported_images} image(s), "
                    f"skipped {skipped_images} existing image(s)."
                ),
            )
        for error in errors:
            messages.warning(request, f"Variant folder sync issue: {error}")
        if skipped_empty_folders:
            messages.info(
                request,
                f"Skipped empty folder(s): {', '.join(skipped_empty_folders)}.",
            )

        return redirect("dashboard:product_edit", pk=pk)


# ── Order fulfillment ─────────────────────────────────────────────────────────

class OrderMarkShippedView(StaffRequiredMixin, View):
    def post(self, request, order_number):
        order = get_object_or_404(Order, order_number=order_number)
        if order.status not in (OrderStatus.PAID, OrderStatus.FULFILLED):
            messages.error(request, "Only paid orders can be marked as shipped.")
            return redirect("dashboard:order_detail", order_number=order_number)

        tracking_number = request.POST.get("tracking_number", "").strip()
        order.status = OrderStatus.SHIPPED
        order.tracking_number = tracking_number
        order.shipped_at = timezone.now()
        order.save(update_fields=["status", "tracking_number", "shipped_at", "updated_at"])

        try:
            _send_shipping_notification(order)
        except Exception:
            import logging as _logging
            _logging.getLogger(__name__).exception(
                "Shipping notification email failed for order %s.", order.order_number
            )

        messages.success(request, f"Order {order.order_number} marked as shipped.")
        return redirect("dashboard:order_detail", order_number=order_number)


def _send_shipping_notification(order):
    from django.conf import settings as django_settings
    from django.core.mail import EmailMultiAlternatives
    from django.template.loader import render_to_string

    context = {"order": order}
    subject = f"Your Order Has Shipped — {order.order_number}"
    text_body = render_to_string("email/order_shipped.txt", context)
    html_body = render_to_string("email/order_shipped.html", context)
    msg = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=django_settings.DEFAULT_FROM_EMAIL,
        to=[order.customer_email],
    )
    msg.attach_alternative(html_body, "text/html")
    msg.send()


class OrderIssueRefundView(StaffRequiredMixin, View):
    def post(self, request, order_number):
        order = get_object_or_404(Order, order_number=order_number)

        if order.status not in (OrderStatus.PAID, OrderStatus.SHIPPED, OrderStatus.FULFILLED):
            messages.error(request, "Only paid/shipped/fulfilled orders can be refunded.")
            return redirect("dashboard:order_detail", order_number=order_number)

        try:
            refund_amount_str = request.POST.get("refund_amount", "").strip()
            refund_amount = Decimal(refund_amount_str) if refund_amount_str else order.total
        except Exception:
            messages.error(request, "Invalid refund amount.")
            return redirect("dashboard:order_detail", order_number=order_number)

        if refund_amount <= 0 or refund_amount > order.total:
            messages.error(request, f"Refund amount must be between $0.01 and ${order.total:.2f}.")
            return redirect("dashboard:order_detail", order_number=order_number)

        try:
            if order.payment_provider == "stripe" and order.provider_payment_id:
                import stripe
                from django.conf import settings as django_settings
                stripe.api_key = django_settings.STRIPE_SECRET_KEY
                stripe.Refund.create(
                    payment_intent=order.provider_payment_id,
                    amount=int(Decimal(str(refund_amount)) * 100),
                )
            elif order.payment_provider == "paypal" and order.provider_payment_id:
                from payments.services import _paypal_access_token, _paypal_base_url, _paypal_request_headers
                import requests as _requests
                access_token = _paypal_access_token()
                resp = _requests.post(
                    f"{_paypal_base_url()}/v2/payments/captures/{order.provider_payment_id}/refund",
                    headers=_paypal_request_headers(access_token),
                    json={"amount": {"currency_code": "USD", "value": f"{refund_amount:.2f}"}},
                    timeout=30,
                )
                if not resp.ok:
                    raise RuntimeError(f"PayPal refund failed: {resp.text}")
        except Exception as exc:
            messages.error(request, f"Payment provider refund failed: {exc}")
            return redirect("dashboard:order_detail", order_number=order_number)

        order.status = OrderStatus.REFUNDED
        order.refund_amount = refund_amount
        order.refunded_at = timezone.now()
        order.save(update_fields=["status", "refund_amount", "refunded_at", "updated_at"])
        messages.success(request, f"Refund of ${refund_amount:.2f} issued for {order.order_number}.")
        return redirect("dashboard:order_detail", order_number=order_number)


# ── Analytics dashboard ───────────────────────────────────────────────────────

class AnalyticsView(StaffRequiredMixin, View):
    template_name = "dashboard/analytics.html"

    def get(self, request):
        import json
        from datetime import timedelta

        now = timezone.now()
        thirty_days_ago = now - timedelta(days=30)

        paid_orders = Order.objects.filter(
            status__in=[OrderStatus.PAID, OrderStatus.SHIPPED, OrderStatus.FULFILLED, OrderStatus.REFUNDED],
            created_at__gte=thirty_days_ago,
        ).order_by("created_at")

        # Revenue by day (last 30 days)
        revenue_by_day: dict = {}
        for i in range(30):
            day = (thirty_days_ago + timedelta(days=i + 1)).date()
            revenue_by_day[str(day)] = Decimal("0.00")
        for order in paid_orders:
            day_str = str(order.created_at.date())
            if day_str in revenue_by_day:
                revenue_by_day[day_str] += order.subtotal - (order.discount_amount or Decimal("0"))

        revenue_labels = json.dumps(list(revenue_by_day.keys()))
        revenue_data = json.dumps([float(v) for v in revenue_by_day.values()])

        # Orders by status
        status_counts = dict(
            Order.objects.values("status").annotate(count=Count("id")).values_list("status", "count")
        )
        status_labels = json.dumps([label for val, label in OrderStatus.choices if val in status_counts])
        status_data = json.dumps([status_counts.get(val, 0) for val, label in OrderStatus.choices if val in status_counts])

        # Top-selling products (by quantity sold)
        top_products = list(
            OrderItem.objects.filter(
                order__status__in=[OrderStatus.PAID, OrderStatus.SHIPPED, OrderStatus.FULFILLED],
            )
            .values("title_snapshot")
            .annotate(total_qty=Sum("quantity"))
            .order_by("-total_qty")[:10]
        )
        top_labels = json.dumps([p["title_snapshot"] for p in top_products])
        top_data = json.dumps([p["total_qty"] for p in top_products])

        total_revenue = sum(revenue_by_day.values())
        total_orders = paid_orders.count()

        return render(request, self.template_name, {
            "revenue_labels": revenue_labels,
            "revenue_data": revenue_data,
            "status_labels": status_labels,
            "status_data": status_data,
            "top_labels": top_labels,
            "top_data": top_data,
            "total_revenue": total_revenue,
            "total_orders": total_orders,
        })


class StorefrontSettingsView(View):
    template_name = "dashboard/storefront_settings.html"

    def _check_staff(self, request):
        if not request.user.is_authenticated or not request.user.is_staff:
            return redirect("login")

    def _products(self):
        from catalog.models import Product, ProductImage, ProductStatus
        return (
            Product.objects.exclude(status=ProductStatus.ARCHIVED)
            .select_related("category")
            .prefetch_related(
                Prefetch("images", queryset=ProductImage.objects.order_by("display_order", "created_at"))
            )
            .order_by("category__name", "title")
        )

    def get(self, request):
        redir = self._check_staff(request)
        if redir:
            return redir
        from core.models import SiteSettings
        from .forms import SiteSettingsForm
        form = SiteSettingsForm(instance=SiteSettings.load())
        return render(request, self.template_name, {
            "form": form,
            "products": self._products(),
        })

    def post(self, request):
        redir = self._check_staff(request)
        if redir:
            return redir
        from core.models import SiteSettings
        from .forms import SiteSettingsForm
        from catalog.models import Product, ProductStatus
        form = SiteSettingsForm(request.POST, instance=SiteSettings.load())
        if form.is_valid():
            form.save()
            featured_ids = set(request.POST.getlist("featured_products"))
            Product.objects.exclude(status=ProductStatus.ARCHIVED).update(is_featured=False)
            if featured_ids:
                Product.objects.filter(pk__in=featured_ids).exclude(
                    status=ProductStatus.ARCHIVED
                ).update(is_featured=True)
            messages.success(request, "Storefront settings saved.")
            return redirect("dashboard:storefront_settings")
        return render(request, self.template_name, {
            "form": form,
            "products": self._products(),
        })
