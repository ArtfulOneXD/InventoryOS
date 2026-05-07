import json
from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Avg, Count, IntegerField, Prefetch, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.views import View
from django.views.decorators.http import require_POST
from django.utils.decorators import method_decorator

from catalog.models import (
    Category,
    Product,
    ProductStatus,
    ProductVariant,
    Review,
)
from catalog.variant_vocab import SIZE_ORDER, normalize_tokens

from .cart import get_cart, save_cart, get_wishlist, save_wishlist, is_in_wishlist
from .rate_limit import is_rate_limited, rate_limit_key


# ── Public catalog views ──────────────────────────────────────────────────────


def _storefront_product_queryset():
    return (
        Product.objects.filter(status=ProductStatus.ACTIVE)
        .select_related("category", "inventory_item")
        .prefetch_related(
            "images",
            Prefetch(
                "variants",
                queryset=ProductVariant.objects.filter(is_active=True)
                .select_related("inventory_item")
                .prefetch_related("attributes"),
                to_attr="active_variants",
            ),
            Prefetch(
                "reviews",
                queryset=Review.objects.filter(is_approved=True).order_by("-created_at"),
                to_attr="_approved_reviews",
            ),
        )
        .annotate(
            review_count=Count("reviews", filter=Q(reviews__is_approved=True), distinct=True),
            average_rating=Avg("reviews__rating", filter=Q(reviews__is_approved=True)),
        )
    )


_CUSTOM_ORDERS_SLUG = "custom-orders-services"


_HOME_ORDERED_IDS_CACHE_KEY = "home_ordered_product_ids"
_HOME_ORDERED_IDS_TTL = 300  # seconds


def _home_ordered_ids(max_custom: int) -> list:
    """Return ordered product IDs for the homepage, cached for 5 minutes."""
    from django.core.cache import cache
    cache_key = f"{_HOME_ORDERED_IDS_CACHE_KEY}:{max_custom}"
    ids = cache.get(cache_key)
    if ids is not None:
        return ids
    excluded_ids = list(
        Product.objects.filter(
            status=ProductStatus.ACTIVE,
            category__slug=_CUSTOM_ORDERS_SLUG,
        )
        .order_by("-is_featured", "-created_at")
        .values_list("id", flat=True)[max_custom:]
    )
    ids = list(
        Product.objects.filter(status=ProductStatus.ACTIVE)
        .exclude(id__in=excluded_ids)
        .annotate(
            units_sold=Coalesce(
                Sum("order_items__quantity",
                    filter=Q(order_items__order__status__in=[
                        "paid", "processing", "shipped", "delivered"
                    ])),
                Value(0),
                output_field=IntegerField(),
            ),
            wishlist_saves=Coalesce(
                Count("variants__persistent_wishlist_items", distinct=True),
                Value(0),
                output_field=IntegerField(),
            ),
        )
        .order_by("-is_featured", "-units_sold", "-wishlist_saves", "-created_at")
        .values_list("id", flat=True)
    )
    cache.set(cache_key, ids, _HOME_ORDERED_IDS_TTL)
    return ids


def _home_products_qs(page_size: int, max_custom: int):
    """Active products in cached popularity order via CASE/WHEN."""
    from django.db.models import Case, When
    ordered_ids = _home_ordered_ids(max_custom)
    if not ordered_ids:
        return _storefront_product_queryset().none()
    preserved_order = Case(
        *[When(pk=pk, then=pos) for pos, pk in enumerate(ordered_ids)],
        output_field=IntegerField(),
    )
    return (
        _storefront_product_queryset()
        .filter(id__in=ordered_ids)
        .annotate(home_order=preserved_order)
        .order_by("home_order")
    )


class HomeView(View):
    template_name = "storefront/home.html"

    def get(self, request):
        from core.models import SiteSettings
        s = SiteSettings.load()
        qs = _home_products_qs(s.home_page_size, s.home_max_custom_orders)
        batch = list(qs[:s.home_page_size + 1])
        has_more = len(batch) > s.home_page_size
        products = batch[:s.home_page_size]
        categories = (
            Category.objects.filter(products__status=ProductStatus.ACTIVE)
            .distinct()
            .prefetch_related("products__images")
            .order_by("display_order", "name")
        )
        return render(request, self.template_name, {
            "products": products,
            "has_more": has_more,
            "categories": categories,
        })


class HomeMoreView(View):
    def get(self, request):
        from core.models import SiteSettings
        s = SiteSettings.load()
        page_size = s.home_page_size
        max_custom = s.home_max_custom_orders
        try:
            page = max(1, int(request.GET.get("page", 2)))
        except (TypeError, ValueError):
            page = 2
        offset = (page - 1) * page_size
        qs = _home_products_qs(page_size, max_custom)
        batch = list(qs[offset: offset + page_size + 1])
        has_more = len(batch) > page_size
        products = batch[:page_size]
        html = render_to_string(
            "storefront/_home_product_cards.html",
            {"products": products},
            request=request,
        )
        return JsonResponse({"html": html, "has_more": has_more})


class ShopView(View):
    template_name = "storefront/shop.html"

    @staticmethod
    def _variant_attribute_names(variant: ProductVariant, dimension: str) -> set[str]:
        """Names of structured attributes attached to this variant for the given dimension.

        Falls back to live tokenizing of option_label when no attributes have been
        attached yet (e.g. legacy data not yet backfilled).
        """
        names = {a.name for a in variant.attributes.all() if a.kind == dimension}
        if names:
            return names
        return set(normalize_tokens(variant.option_label or "", dimension))

    def _product_matches_dimension(self, product: Product, dimension: str, value: str) -> bool:
        desired = value.strip()
        if not desired:
            return True
        for variant in getattr(product, "active_variants", []):
            if desired in self._variant_attribute_names(variant, dimension):
                return True
        fallback_value = getattr(product, dimension, "").strip()
        if fallback_value and desired in normalize_tokens(fallback_value, dimension):
            return True
        return False

    def _collect_dimension_options(self, products: list[Product], dimension: str) -> list[str]:
        seen: set[str] = set()
        options: list[str] = []
        for product in products:
            for variant in getattr(product, "active_variants", []):
                for name in self._variant_attribute_names(variant, dimension):
                    if name not in seen:
                        seen.add(name)
                        options.append(name)
            for name in normalize_tokens(getattr(product, dimension, "") or "", dimension):
                if name not in seen:
                    seen.add(name)
                    options.append(name)

        if dimension == "size":
            options.sort(key=lambda t: (SIZE_ORDER.get(t, 99), t.casefold()))
        else:
            options.sort(key=str.casefold)
        return options

    def get(self, request):
        qs = _storefront_product_queryset().order_by("title")

        search = request.GET.get("search", "").strip()
        category_slug = request.GET.get("category", "").strip()
        color_filter = request.GET.get("color", "").strip()
        size_filter = request.GET.get("size", "").strip()
        sort = request.GET.get("sort", "name").strip()

        try:
            price_min = Decimal(request.GET.get("price_min", "")) if request.GET.get("price_min") else None
        except Exception:
            price_min = None
        try:
            price_max = Decimal(request.GET.get("price_max", "")) if request.GET.get("price_max") else None
        except Exception:
            price_max = None

        if search:
            qs = qs.filter(title__icontains=search)
        if category_slug:
            qs = qs.filter(category__slug=category_slug)
        categories = (
            Category.objects.filter(products__status=ProductStatus.ACTIVE)
            .distinct()
            .order_by("name")
        )

        base_products = list(qs)
        colors = self._collect_dimension_options(base_products, "color")
        sizes = self._collect_dimension_options(base_products, "size")

        products = [
            product
            for product in base_products
            if self._product_matches_dimension(product, "color", color_filter)
            and self._product_matches_dimension(product, "size", size_filter)
            and (price_min is None or product.price >= price_min)
            and (price_max is None or product.price <= price_max)
        ]

        if sort == "newest":
            products.sort(key=lambda product: product.created_at, reverse=True)
        elif sort == "price_low":
            products.sort(key=lambda product: product.price)
        elif sort == "price_high":
            products.sort(key=lambda product: product.price, reverse=True)
        else:
            sort = "name"
            products.sort(key=lambda product: product.title.casefold())

        price_presets = [
            ("Under $50", "", "50"),
            ("$50–$100", "50", "100"),
            ("$100–$200", "100", "200"),
            ("$200+", "200", ""),
        ]
        paginator = Paginator(products, 24)
        page_obj = paginator.get_page(request.GET.get("page"))

        query_params = request.GET.copy()
        query_params.pop("page", None)
        preserved_query = query_params.urlencode()

        return render(request, self.template_name, {
            "products": page_obj.object_list,
            "page_obj": page_obj,
            "paginator": paginator,
            "preserved_query": preserved_query,
            "categories": categories,
            "search": search,
            "category_slug": category_slug,
            "color_filter": color_filter,
            "size_filter": size_filter,
            "sort": sort,
            "sort_options": [
                ("name", "Name"),
                ("newest", "Newest"),
                ("price_low", "Price: Low to High"),
                ("price_high", "Price: High to Low"),
            ],
            "colors": colors,
            "sizes": sizes,
            "price_min": str(price_min) if price_min is not None else "",
            "price_max": str(price_max) if price_max is not None else "",
            "price_presets": price_presets,
        })


class ProductDetailView(View):
    template_name = "storefront/product_detail.html"

    def _order_images(self, listing_images):
        primary = next((img for img in listing_images if img.is_primary), None) or (listing_images[0] if listing_images else None)
        secondary = next((img for img in listing_images if img.is_secondary and img != primary), None)
        rest = sorted(
            [img for img in listing_images if img != primary and img != secondary],
            key=lambda x: (x.listing_order, x.display_order),
        )
        ordered = []
        if primary:
            ordered.append(primary)
        if secondary:
            ordered.append(secondary)
        ordered.extend(rest)
        return ordered, primary

    @staticmethod
    def _related_products(product):
        if not product.category_id:
            return []
        return list(
            _storefront_product_queryset()
            .filter(category_id=product.category_id)
            .exclude(pk=product.pk)
            .order_by("?")[:4]
        )

    def get(self, request, slug):
        product = get_object_or_404(
            _storefront_product_queryset().prefetch_related("variants__inventory_item"),
            slug=slug,
        )

        all_images = list(product.images.all())
        variants = [v for v in product.variants.all() if v.is_active]

        # Check if we have named variants (option_label set on at least one)
        has_named_variants = any(v.option_label for v in variants)

        if has_named_variants:
            default_variant = next((v for v in variants if v.is_default), None) or (variants[0] if variants else None)

            # Build per-variant image sets and JSON data for JS
            variants_json = {}
            for v in variants:
                v_images = [img for img in all_images if img.variant_id == v.pk and img.is_active_listing]
                if not v_images:
                    # Fall back to unassigned listing images
                    v_images = [img for img in all_images if img.variant_id is None and img.is_active_listing]
                ordered, primary = self._order_images(v_images)
                variants_json[str(v.pk)] = {
                    "price": str(v.price),
                    "in_stock": not v.is_sold_out,
                    "stock": v.available_stock,
                    "images": [
                        {"url": img.image.url, "full": img.image.url}
                        for img in ordered
                    ],
                }

            # Initial display uses default variant
            if default_variant:
                init_images_raw = [img for img in all_images if img.variant_id == default_variant.pk and img.is_active_listing]
                if not init_images_raw:
                    init_images_raw = [img for img in all_images if img.variant_id is None and img.is_active_listing]
                ordered_images, primary_image = self._order_images(init_images_raw)
                qty = default_variant.available_stock
            else:
                ordered_images, primary_image = self._order_images(
                    [img for img in all_images if img.is_active_listing]
                )
                qty = 0

            related = self._related_products(product)
            return render(request, self.template_name, {
                "product": product,
                "approved_reviews": product.approved_reviews,
                "qty_available": qty,
                "product_images": ordered_images,
                "primary_image": primary_image,
                "variants": variants,
                "default_variant": default_variant,
                "has_named_variants": True,
                "variants_json": json.dumps(variants_json),
                "related_products": related,
                "default_variant_in_wishlist": is_in_wishlist(request, str(default_variant.pk)) if default_variant else False,
            })

        else:
            # Single-variant or no variants — original behaviour
            default_variant = next((v for v in variants if v.is_default), None) or (variants[0] if variants else None)
            try:
                qty = product.inventory_item.quantity_available
            except Exception:
                qty = 0

            listing_images = [img for img in all_images if img.is_active_listing]
            ordered_images, primary_image = self._order_images(listing_images)

            related = self._related_products(product)
            return render(request, self.template_name, {
                "product": product,
                "approved_reviews": product.approved_reviews,
                "qty_available": qty,
                "product_images": ordered_images,
                "primary_image": primary_image,
                "variants": variants,
                "default_variant": default_variant,
                "has_named_variants": False,
                "variants_json": "{}",
                "related_products": related,
                "default_variant_in_wishlist": is_in_wishlist(request, str(default_variant.pk)) if default_variant else False,
            })


# ── Cart helpers ──────────────────────────────────────────────────────────────

def _variant_stock(variant: ProductVariant) -> int:
    return variant.available_stock


def _variant_max_allowed(variant: ProductVariant) -> int:
    if variant.product.is_one_of_a_kind:
        return 1
    return _variant_stock(variant)


# ── Cart views ────────────────────────────────────────────────────────────────

class CartView(View):
    template_name = "storefront/cart.html"

    def get(self, request):
        raw = get_cart(request)
        items = []
        subtotal = Decimal("0.00")
        changed = False

        variant_pks = list(raw.keys())
        variants_by_pk = {
            str(v.pk): v
            for v in ProductVariant.objects.filter(pk__in=variant_pks)
            .select_related("product__category", "product__inventory_item", "inventory_item")
            .prefetch_related("product__images")
        }

        for pk_str, entry in list(raw.items()):
            variant = variants_by_pk.get(pk_str)
            if variant is None or variant.product.status != ProductStatus.ACTIVE or not variant.is_active:
                del raw[pk_str]
                changed = True
                continue

            qty = entry["qty"]
            stock = _variant_stock(variant)
            max_qty = _variant_max_allowed(variant)
            if qty > max_qty:
                qty = max_qty
                raw[pk_str]["qty"] = qty
                changed = True

            if qty == 0:
                del raw[pk_str]
                changed = True
                continue

            price = Decimal(entry["price"])
            line_total = price * qty
            subtotal += line_total
            items.append({
                "variant": variant,
                "product": variant.product,
                "option_label": entry.get("option_label", ""),
                "qty": qty,
                "price": price,
                "line_total": line_total,
                "pk_str": pk_str,
                "stock": stock,
                "max_qty": max_qty,
            })

        if changed:
            save_cart(request, raw)

        return render(request, self.template_name, {
            "items": items,
            "subtotal": subtotal,
        })


class AddToCartView(View):
    def post(self, request, product_id):
        product = get_object_or_404(
            Product.objects.select_related("inventory_item")
            .prefetch_related("variants__inventory_item"),
            pk=product_id,
            status=ProductStatus.ACTIVE,
        )

        # Determine which variant to add
        variant_id = request.POST.get("variant_id", "").strip()
        if variant_id:
            try:
                variant = product.variants.get(pk=variant_id, is_active=True)
            except ProductVariant.DoesNotExist:
                variant = None
        else:
            variant = None

        if variant is None:
            variant = product.variants.filter(is_default=True, is_active=True).first()
        if variant is None:
            variant = product.variants.filter(is_active=True).first()
        if variant is None:
            messages.error(request, f'"{product.title}" is not available.')
            return redirect("storefront:product_detail", slug=product.slug)

        stock = _variant_stock(variant)
        if stock == 0:
            messages.error(request, f'"{product.title}" is sold out.')
            return redirect("storefront:product_detail", slug=product.slug)

        try:
            requested = int(request.POST.get("quantity", 1))
            if requested < 1:
                raise ValueError
        except (ValueError, TypeError):
            requested = 1

        max_qty = _variant_max_allowed(variant)
        cart = get_cart(request)
        key = str(variant.pk)

        current_in_cart = cart.get(key, {}).get("qty", 0)
        new_qty = current_in_cart + requested

        if new_qty > max_qty:
            if product.is_one_of_a_kind:
                messages.error(request, f'"{product.title}" is one of a kind — you can only order 1.')
            else:
                messages.error(
                    request,
                    f'Only {stock} unit{"s" if stock != 1 else ""} of "{product.title}" available '
                    f'(you already have {current_in_cart} in your cart).',
                )
            return redirect("storefront:product_detail", slug=product.slug)

        title = product.title
        if variant.option_label:
            title = f"{product.title} — {variant.option_label}"

        cart[key] = {
            "qty": new_qty,
            "price": str(variant.price),
            "title": title,
            "product_id": str(product.pk),
            "variant_id": str(variant.pk),
            "option_label": variant.option_label,
        }
        save_cart(request, cart)
        messages.success(request, f'"{title}" added to your cart.')
        return redirect("storefront:cart")


class UpdateCartView(View):
    def post(self, request, variant_id):
        key = str(variant_id)
        cart = get_cart(request)

        if key not in cart:
            return redirect("storefront:cart")

        try:
            new_qty = int(request.POST.get("quantity", 1))
        except (ValueError, TypeError):
            new_qty = 1

        if new_qty <= 0:
            del cart[key]
            save_cart(request, cart)
            messages.success(request, "Item removed from cart.")
            return redirect("storefront:cart")

        try:
            variant = ProductVariant.objects.select_related(
                "product__inventory_item", "inventory_item"
            ).get(pk=variant_id, is_active=True, product__status=ProductStatus.ACTIVE)
        except ProductVariant.DoesNotExist:
            del cart[key]
            save_cart(request, cart)
            return redirect("storefront:cart")

        max_qty = _variant_max_allowed(variant)
        if new_qty > max_qty:
            new_qty = max_qty
            if variant.product.is_one_of_a_kind:
                messages.warning(request, f'"{variant.product.title}" is one of a kind — quantity capped at 1.')
            else:
                messages.warning(request, f'Quantity adjusted to {max_qty} — that\'s all we have in stock.')

        cart[key]["qty"] = new_qty
        save_cart(request, cart)
        return redirect("storefront:cart")


class RemoveFromCartView(View):
    def post(self, request, variant_id):
        key = str(variant_id)
        cart = get_cart(request)
        title = cart.get(key, {}).get("title", "Item")
        cart.pop(key, None)
        save_cart(request, cart)
        messages.success(request, f'"{title}" removed from cart.')
        return redirect("storefront:cart")


# ── Wishlist ──────────────────────────────────────────────────────────────────

class WishlistView(View):
    template_name = "storefront/wishlist.html"

    def get(self, request):
        wishlist_pks = get_wishlist(request)
        items = []
        if wishlist_pks:
            variants = (
                ProductVariant.objects.filter(pk__in=wishlist_pks, is_active=True)
                .select_related("inventory_item")
                .prefetch_related(
                    Prefetch(
                        "product",
                        queryset=_storefront_product_queryset(),
                    )
                )
                .filter(product__status=ProductStatus.ACTIVE)
            )
            for v in variants:
                items.append({"variant": v, "product": v.product})
        return render(request, self.template_name, {"items": items})


@method_decorator(require_POST, name="dispatch")
class WishlistToggleView(View):
    def post(self, request, variant_id):
        key = str(variant_id)
        wishlist = get_wishlist(request)
        if key in wishlist:
            wishlist.discard(key)
            in_wl = False
        else:
            wishlist.add(key)
            in_wl = True
        save_wishlist(request, wishlist)
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"in_wishlist": in_wl})
        return redirect(request.META.get("HTTP_REFERER") or "storefront:shop")


# ── Newsletter ────────────────────────────────────────────────────────────────

@method_decorator(require_POST, name="dispatch")
class NewsletterSubscribeView(View):
    def post(self, request):
        from .models import NewsletterSubscriber
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

        if is_rate_limited(rate_limit_key("newsletter", request), limit=5, window_seconds=3600):
            msg = "Too many requests. Please try again later."
            if is_ajax:
                return JsonResponse({"ok": False, "message": msg}, status=429)
            messages.error(request, msg)
            return redirect(request.META.get("HTTP_REFERER") or "storefront:home")

        email = request.POST.get("email", "").strip().lower()

        if not email or "@" not in email:
            if is_ajax:
                return JsonResponse({"ok": False, "message": "Please enter a valid email address."})
            messages.error(request, "Please enter a valid email address.")
            return redirect(request.META.get("HTTP_REFERER") or "storefront:home")

        _, created = NewsletterSubscriber.objects.get_or_create(email=email)
        if created:
            msg = "You're on the list! We'll be in touch."
        else:
            msg = "You're already subscribed — thank you!"

        if is_ajax:
            return JsonResponse({"ok": True, "message": msg})
        messages.success(request, msg)
        return redirect(request.META.get("HTTP_REFERER") or "storefront:home")


# ── Back-in-stock alert ───────────────────────────────────────────────────────

@method_decorator(require_POST, name="dispatch")
class StockAlertView(View):
    def post(self, request, variant_id):
        from catalog.models import StockAlert
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

        if is_rate_limited(rate_limit_key("stock_alert", request), limit=10, window_seconds=3600):
            msg = "Too many requests. Please try again later."
            if is_ajax:
                return JsonResponse({"ok": False, "message": msg}, status=429)
            messages.error(request, msg)
            return redirect(request.META.get("HTTP_REFERER") or "storefront:shop")

        email = request.POST.get("email", "").strip().lower()

        if not email or "@" not in email:
            msg = "Please enter a valid email address."
            if is_ajax:
                return JsonResponse({"ok": False, "message": msg})
            messages.error(request, msg)
            return redirect(request.META.get("HTTP_REFERER") or "storefront:shop")

        variant = get_object_or_404(ProductVariant, pk=variant_id, is_active=True)
        _, created = StockAlert.objects.get_or_create(email=email, variant=variant)
        if created:
            msg = "Got it! We'll email you when it's back in stock."
        else:
            msg = "You're already on the notify list for this item."

        if is_ajax:
            return JsonResponse({"ok": True, "message": msg})
        messages.success(request, msg)
        return redirect(request.META.get("HTTP_REFERER") or "storefront:shop")


# ── Buy Now ───────────────────────────────────────────────────────────────────

@method_decorator(require_POST, name="dispatch")
class BuyNowView(View):
    """Clear cart, add a single item, and redirect straight to checkout."""

    def post(self, request, product_id):
        product = get_object_or_404(
            Product.objects.select_related("inventory_item")
            .prefetch_related("variants__inventory_item"),
            pk=product_id,
            status=ProductStatus.ACTIVE,
        )

        variant_id = request.POST.get("variant_id", "").strip()
        variant = None
        if variant_id:
            try:
                variant = product.variants.get(pk=variant_id, is_active=True)
            except ProductVariant.DoesNotExist:
                pass
        if variant is None:
            variant = product.variants.filter(is_default=True, is_active=True).first()
        if variant is None:
            variant = product.variants.filter(is_active=True).first()
        if variant is None:
            messages.error(request, f'"{product.title}" is not available.')
            return redirect("storefront:product_detail", slug=product.slug)

        if variant.available_stock == 0:
            messages.error(request, f'"{product.title}" is sold out.')
            return redirect("storefront:product_detail", slug=product.slug)

        title = product.title
        if variant.option_label:
            title = f"{product.title} — {variant.option_label}"

        save_cart(request, {
            str(variant.pk): {
                "qty": 1,
                "price": str(variant.price),
                "title": title,
                "product_id": str(product.pk),
                "variant_id": str(variant.pk),
                "option_label": variant.option_label,
            }
        })
        return redirect("checkout")


# ── Product reviews ───────────────────────────────────────────────────────────

@method_decorator(require_POST, name="dispatch")
class ReviewSubmitView(View):
    def post(self, request, slug):
        from catalog.models import Review
        product = get_object_or_404(Product, slug=slug, status=ProductStatus.ACTIVE)

        display_name = request.POST.get("display_name", "").strip()
        email = request.POST.get("email", "").strip().lower()
        body = request.POST.get("body", "").strip()
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

        try:
            rating = int(request.POST.get("rating", 0))
            if not (1 <= rating <= 5):
                raise ValueError
        except (ValueError, TypeError):
            msg = "Please select a rating from 1 to 5 stars."
            if is_ajax:
                return JsonResponse({"ok": False, "message": msg})
            messages.error(request, msg)
            return redirect("storefront:product_detail", slug=slug)

        if not display_name or not email or "@" not in email or not body:
            msg = "Please fill in all required fields."
            if is_ajax:
                return JsonResponse({"ok": False, "message": msg})
            messages.error(request, msg)
            return redirect("storefront:product_detail", slug=slug)

        Review.objects.create(
            product=product,
            display_name=display_name,
            email=email,
            rating=rating,
            body=body,
            is_approved=False,
        )

        msg = "Thank you for your review! It will appear once approved."
        if is_ajax:
            return JsonResponse({"ok": True, "message": msg})
        messages.success(request, msg)
        return redirect("storefront:product_detail", slug=slug)


class ContactView(View):
    template_name = "storefront/contact.html"

    def get(self, request):
        from .forms import ContactForm
        return render(request, self.template_name, {"form": ContactForm()})

    def post(self, request):
        from .forms import ContactForm
        from django.core.mail import send_mail
        from django.conf import settings
        form = ContactForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            body = (
                f"Name: {d['name']}\n"
                f"Email: {d['email']}\n"
                f"Phone: {d.get('phone') or '—'}\n\n"
                f"{d['message']}"
            )
            try:
                from django.core.mail import EmailMessage
                msg = EmailMessage(
                    subject=f"[Lora's Treasures] Message from {d['name']}",
                    body=body,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=["germanmelnik78@gmail.com"],
                    reply_to=[f"{d['name']} <{d['email']}>"],
                )
                msg.send(fail_silently=False)
            except Exception:
                pass
            messages.success(request, "Thanks for reaching out — we'll get back to you within 1–2 business days.")
            return redirect("storefront:contact")
        return render(request, self.template_name, {"form": form})
