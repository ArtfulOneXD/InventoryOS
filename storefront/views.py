from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from catalog.models import Category, Product, ProductStatus

from .cart import cart_item_count, get_cart, save_cart


# ── Public catalog views ──────────────────────────────────────────────────────

class HomeView(View):
    template_name = "storefront/home.html"

    def get(self, request):
        products = (
            Product.objects.filter(status=ProductStatus.ACTIVE)
            .select_related("category", "inventory_item")
            .order_by("-created_at")[:8]
        )
        return render(request, self.template_name, {"products": products})


class ShopView(View):
    template_name = "storefront/shop.html"

    def get(self, request):
        qs = (
            Product.objects.filter(status=ProductStatus.ACTIVE)
            .select_related("category", "inventory_item")
            .order_by("title")
        )

        search = request.GET.get("search", "").strip()
        category_slug = request.GET.get("category", "").strip()

        if search:
            qs = qs.filter(title__icontains=search)
        if category_slug:
            qs = qs.filter(category__slug=category_slug)

        categories = (
            Category.objects.filter(products__status=ProductStatus.ACTIVE)
            .distinct()
            .order_by("name")
        )

        return render(request, self.template_name, {
            "products": qs,
            "categories": categories,
            "search": search,
            "category_slug": category_slug,
        })


class ProductDetailView(View):
    template_name = "storefront/product_detail.html"

    def get(self, request, slug):
        product = get_object_or_404(
            Product.objects.select_related("category", "inventory_item"),
            slug=slug,
            status=ProductStatus.ACTIVE,
        )
        try:
            qty = product.inventory_item.quantity_available
        except Exception:
            qty = 0

        return render(request, self.template_name, {
            "product": product,
            "qty_available": qty,
        })


# ── Cart helpers ──────────────────────────────────────────────────────────────

def _available_stock(product: Product) -> int:
    try:
        return product.inventory_item.quantity_available
    except Exception:
        return 0


def _max_allowed(product: Product) -> int:
    """Maximum units a customer may put in their cart for this product."""
    if product.is_one_of_a_kind:
        return 1
    return _available_stock(product)


# ── Cart views ────────────────────────────────────────────────────────────────

class CartView(View):
    template_name = "storefront/cart.html"

    def get(self, request):
        raw = get_cart(request)
        items = []
        subtotal = Decimal("0.00")
        changed = False

        # Fetch all products in one query.
        pks = list(raw.keys())
        products_by_pk = {
            str(p.pk): p
            for p in Product.objects.filter(pk__in=pks).select_related("category", "inventory_item")
        }

        for pk_str, entry in list(raw.items()):
            product = products_by_pk.get(pk_str)
            if product is None or product.status != ProductStatus.ACTIVE:
                # Product removed or deactivated — silently drop from cart.
                del raw[pk_str]
                changed = True
                continue

            qty = entry["qty"]
            max_qty = _max_allowed(product)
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
                "product": product,
                "qty": qty,
                "price": price,
                "line_total": line_total,
                "pk_str": pk_str,
                "stock": _available_stock(product),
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
            Product.objects.select_related("inventory_item"),
            pk=product_id,
            status=ProductStatus.ACTIVE,
        )

        stock = _available_stock(product)
        if stock == 0:
            messages.error(request, f'"{product.title}" is sold out.')
            return redirect("storefront:product_detail", slug=product.slug)

        try:
            requested = int(request.POST.get("quantity", 1))
            if requested < 1:
                raise ValueError
        except (ValueError, TypeError):
            requested = 1

        max_qty = _max_allowed(product)
        cart = get_cart(request)
        pk_str = str(product.pk)

        current_in_cart = cart.get(pk_str, {}).get("qty", 0)
        new_qty = current_in_cart + requested

        if new_qty > max_qty:
            if product.is_one_of_a_kind:
                messages.error(
                    request,
                    f'"{product.title}" is one of a kind — you can only order 1.',
                )
            else:
                messages.error(
                    request,
                    f'Only {stock} unit{"s" if stock != 1 else ""} of "{product.title}" available '
                    f'(you already have {current_in_cart} in your cart).',
                )
            return redirect("storefront:product_detail", slug=product.slug)

        cart[pk_str] = {
            "qty": new_qty,
            "price": str(product.price),
            "title": product.title,
        }
        save_cart(request, cart)
        messages.success(request, f'"{product.title}" added to your cart.')
        return redirect("storefront:cart")


class UpdateCartView(View):
    def post(self, request, product_id):
        pk_str = str(product_id)
        cart = get_cart(request)

        if pk_str not in cart:
            return redirect("storefront:cart")

        try:
            new_qty = int(request.POST.get("quantity", 1))
        except (ValueError, TypeError):
            new_qty = 1

        if new_qty <= 0:
            del cart[pk_str]
            save_cart(request, cart)
            messages.success(request, "Item removed from cart.")
            return redirect("storefront:cart")

        # Re-validate against current stock.
        try:
            product = Product.objects.select_related("inventory_item").get(
                pk=product_id, status=ProductStatus.ACTIVE
            )
        except Product.DoesNotExist:
            del cart[pk_str]
            save_cart(request, cart)
            return redirect("storefront:cart")

        max_qty = _max_allowed(product)
        if new_qty > max_qty:
            new_qty = max_qty
            if product.is_one_of_a_kind:
                messages.warning(request, f'"{product.title}" is one of a kind — quantity capped at 1.')
            else:
                messages.warning(
                    request,
                    f'Quantity adjusted to {max_qty} — that\'s all we have in stock.',
                )

        cart[pk_str]["qty"] = new_qty
        save_cart(request, cart)
        return redirect("storefront:cart")


class RemoveFromCartView(View):
    def post(self, request, product_id):
        pk_str = str(product_id)
        cart = get_cart(request)
        title = cart.get(pk_str, {}).get("title", "Item")
        cart.pop(pk_str, None)
        save_cart(request, cart)
        messages.success(request, f'"{title}" removed from cart.')
        return redirect("storefront:cart")
