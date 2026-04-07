import logging
from decimal import Decimal

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from catalog.models import Product, ProductStatus, ProductVariant
from storefront.cart import get_cart, save_cart

from .forms import CheckoutForm
from .models import Order, OrderItem, OrderStatus

logger = logging.getLogger(__name__)

ORDER_SESSION_KEY = "pending_order_id"


class CheckoutGatewayView(View):
    """
    /checkout/start/ — lets the customer choose guest or sign-in before the form.
    Already-authenticated users are forwarded directly to /checkout/.
    """

    def get(self, request):
        if request.user.is_authenticated:
            return redirect("checkout")
        return render(request, "storefront/checkout_start.html")


class CheckoutView(View):
    template_name = "storefront/checkout.html"

    def _build_cart_items(self, request):
        """
        Return enriched cart items and subtotal, or ([], 0) if cart is empty/invalid.
        Silently drops variants/products that are no longer active.
        """
        raw = get_cart(request)
        if not raw:
            return [], Decimal("0.00")

        variant_pks = list(raw.keys())
        variants_by_pk = {
            str(v.pk): v
            for v in ProductVariant.objects.filter(pk__in=variant_pks, is_active=True)
            .select_related("product", "inventory_item")
            .filter(product__status=ProductStatus.ACTIVE)
        }

        items = []
        subtotal = Decimal("0.00")
        for pk_str, entry in raw.items():
            variant = variants_by_pk.get(pk_str)
            if variant is None:
                continue
            stock = variant.available_stock
            qty = min(entry["qty"], stock)
            if qty <= 0:
                continue
            price = Decimal(entry["price"])
            option_label = entry.get("option_label", "")
            items.append({
                "product": variant.product,
                "variant": variant,
                "option_label": option_label,
                "qty": qty,
                "price": price,
            })
            subtotal += price * qty

        return items, subtotal

    def get(self, request):
        items, subtotal = self._build_cart_items(request)
        if not items:
            messages.warning(request, "Your cart is empty.")
            return redirect("storefront:cart")

        form = CheckoutForm()
        return render(request, self.template_name, {
            "form": form,
            "items": items,
            "subtotal": subtotal,
        })

    def post(self, request):
        items, subtotal = self._build_cart_items(request)
        if not items:
            messages.warning(request, "Your cart is empty.")
            return redirect("storefront:cart")

        form = CheckoutForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {
                "form": form,
                "items": items,
                "subtotal": subtotal,
            })

        d = form.cleaned_data

        # Create Order (status: pending_payment)
        order = Order.objects.create(
            status=OrderStatus.PENDING_PAYMENT,
            customer_first_name=d["first_name"],
            customer_last_name=d["last_name"],
            customer_email=d["email"],
            customer_phone=d.get("phone", ""),
            shipping_address_line1=d["address_line1"],
            shipping_address_line2=d.get("address_line2", ""),
            shipping_city=d["city"],
            shipping_state=d["state"],
            shipping_postal_code=d["postal_code"],
            shipping_country=d["country"],
            notes=d.get("notes", ""),
            subtotal=subtotal,
        )

        # Copy cart into OrderItem rows with price snapshots.
        for item in items:
            qty = item["qty"]
            price = item["price"]
            title = item["product"].title
            if item.get("option_label"):
                title = f"{title} — {item['option_label']}"
            OrderItem.objects.create(
                order=order,
                product=item["product"],
                variant=item["variant"],
                title_snapshot=title,
                price_snapshot=price,
                quantity=qty,
                line_total=price * qty,
            )

        # Store order id in session so success/cancel pages can retrieve it.
        request.session[ORDER_SESSION_KEY] = order.pk

        # Hand off to Square.
        try:
            from payments.services import create_square_checkout
            checkout_url = create_square_checkout(order)
            return redirect(checkout_url)
        except Exception:
            logger.exception("Failed to create Square checkout for order %s.", order.order_number)
            messages.error(
                request,
                "We couldn't connect to our payment provider. Please try again or contact us.",
            )
            order.status = OrderStatus.FAILED
            order.save(update_fields=["status", "updated_at"])
            return render(request, self.template_name, {
                "form": form,
                "items": items,
                "subtotal": subtotal,
            })


class CheckoutSuccessView(View):
    template_name = "storefront/checkout_success.html"

    def get(self, request):
        order_pk = request.session.get(ORDER_SESSION_KEY)
        order = None
        if order_pk:
            try:
                order = Order.objects.prefetch_related("items").get(pk=order_pk)
            except Order.DoesNotExist:
                pass

        # Clear the cart regardless.
        save_cart(request, {})
        if ORDER_SESSION_KEY in request.session:
            del request.session[ORDER_SESSION_KEY]

        show_register_prompt = (
            not request.user.is_authenticated
            and not request.session.get("hide_register_prompt", False)
        )
        return render(request, self.template_name, {
            "order": order,
            "show_register_prompt": show_register_prompt,
        })


class CheckoutCancelView(View):
    template_name = "storefront/checkout_cancel.html"

    def get(self, request):
        order_pk = request.session.get(ORDER_SESSION_KEY)
        order = None
        if order_pk:
            try:
                order = Order.objects.get(pk=order_pk)
                if order.status == OrderStatus.PENDING_PAYMENT:
                    order.status = OrderStatus.CANCELLED
                    order.save(update_fields=["status", "updated_at"])
            except Order.DoesNotExist:
                pass

        return render(request, self.template_name, {"order": order})


class OrderConfirmationView(View):
    template_name = "storefront/order_confirmation.html"

    def get(self, request, order_number):
        order = get_object_or_404(
            Order.objects.prefetch_related("items"),
            order_number=order_number,
        )
        return render(request, self.template_name, {"order": order})
