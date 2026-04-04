import logging
from decimal import Decimal

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from catalog.models import Product, ProductStatus
from storefront.cart import get_cart, save_cart

from .forms import CheckoutForm
from .models import Order, OrderItem, OrderStatus

logger = logging.getLogger(__name__)

ORDER_SESSION_KEY = "pending_order_id"


class CheckoutView(View):
    template_name = "storefront/checkout.html"

    def _build_cart_items(self, request):
        """
        Return enriched cart items and subtotal, or ([], 0) if cart is empty/invalid.
        Silently drops products that are no longer active.
        """
        raw = get_cart(request)
        if not raw:
            return [], Decimal("0.00")

        pks = list(raw.keys())
        products_by_pk = {
            str(p.pk): p
            for p in Product.objects.filter(pk__in=pks, status=ProductStatus.ACTIVE)
            .select_related("inventory_item")
        }

        items = []
        subtotal = Decimal("0.00")
        for pk_str, entry in raw.items():
            product = products_by_pk.get(pk_str)
            if product is None:
                continue
            qty = min(entry["qty"], product.inventory_item.quantity_available)
            if qty <= 0:
                continue
            price = Decimal(entry["price"])
            items.append({"product": product, "qty": qty, "price": price})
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
            OrderItem.objects.create(
                order=order,
                product=item["product"],
                title_snapshot=item["product"].title,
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

        return render(request, self.template_name, {"order": order})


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
