import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from catalog.models import Category, Product, ProductStatus, ProductVariant

from .cart import cart_item_count, get_cart, save_cart


# ── Public catalog views ──────────────────────────────────────────────────────

class HomeView(View):
    template_name = "storefront/home.html"

    def get(self, request):
        products = (
            Product.objects.filter(status=ProductStatus.ACTIVE)
            .select_related("category", "inventory_item")
            .prefetch_related(
                "images",
                Prefetch(
                    "variants",
                    queryset=ProductVariant.objects.filter(is_active=True).select_related("inventory_item"),
                    to_attr="active_variants",
                ),
            )
            .order_by("-created_at")[:8]
        )
        return render(request, self.template_name, {"products": products})


class ShopView(View):
    template_name = "storefront/shop.html"

    def get(self, request):
        qs = (
            Product.objects.filter(status=ProductStatus.ACTIVE)
            .select_related("category", "inventory_item")
            .prefetch_related(
                "images",
                Prefetch(
                    "variants",
                    queryset=ProductVariant.objects.filter(is_active=True).select_related("inventory_item"),
                    to_attr="active_variants",
                ),
            )
            .order_by("title")
        )

        search = request.GET.get("search", "").strip()
        category_slug = request.GET.get("category", "").strip()
        color_filter = request.GET.get("color", "").strip()
        size_filter = request.GET.get("size", "").strip()

        if search:
            qs = qs.filter(title__icontains=search)
        if category_slug:
            qs = qs.filter(category__slug=category_slug)
        if color_filter:
            qs = qs.filter(
                variants__is_active=True,
                variants__option_type__iexact="Color",
                variants__option_label__iexact=color_filter,
            ).distinct()
        if size_filter:
            qs = qs.filter(
                variants__is_active=True,
                variants__option_type__iexact="Size",
                variants__option_label__iexact=size_filter,
            ).distinct()

        categories = (
            Category.objects.filter(products__status=ProductStatus.ACTIVE)
            .distinct()
            .order_by("name")
        )

        active_variant_base = ProductVariant.objects.filter(
            product__status=ProductStatus.ACTIVE,
            is_active=True,
        )
        colors = (
            active_variant_base.filter(option_type__iexact="Color")
            .exclude(option_label="")
            .values_list("option_label", flat=True)
            .distinct()
            .order_by("option_label")
        )
        sizes = (
            active_variant_base.filter(option_type__iexact="Size")
            .exclude(option_label="")
            .values_list("option_label", flat=True)
            .distinct()
            .order_by("option_label")
        )

        return render(request, self.template_name, {
            "products": qs,
            "categories": categories,
            "search": search,
            "category_slug": category_slug,
            "color_filter": color_filter,
            "size_filter": size_filter,
            "colors": list(colors),
            "sizes": list(sizes),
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

    def get(self, request, slug):
        product = get_object_or_404(
            Product.objects.select_related("category", "inventory_item")
            .prefetch_related("images", "variants__inventory_item"),
            slug=slug,
            status=ProductStatus.ACTIVE,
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

            return render(request, self.template_name, {
                "product": product,
                "qty_available": qty,
                "product_images": ordered_images,
                "primary_image": primary_image,
                "variants": variants,
                "default_variant": default_variant,
                "has_named_variants": True,
                "variants_json": json.dumps(variants_json),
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

            return render(request, self.template_name, {
                "product": product,
                "qty_available": qty,
                "product_images": ordered_images,
                "primary_image": primary_image,
                "variants": variants,
                "default_variant": default_variant,
                "has_named_variants": False,
                "variants_json": "{}",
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
