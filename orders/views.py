import logging
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.decorators.csrf import ensure_csrf_cookie
from django.utils.decorators import method_decorator

from catalog.models import ProductStatus, ProductVariant
from payments.services import (
    PAYMENT_PROVIDER_CHOICES,
    create_stripe_checkout,
    is_payment_provider_enabled,
    is_paypal_enabled,
    is_stripe_enabled,
)
from storefront.cart import get_cart, save_cart

from .forms import CheckoutForm
from .models import AbandonedCart, DiscountCode, Order, OrderItem, OrderStatus

logger = logging.getLogger(__name__)

ORDER_SESSION_KEY = "pending_order_id"
SHIPPING_METHOD_CHOICES = (
    ("standard", "Standard Shipping"),
    ("priority", "Priority Shipping"),
)


def _normalized_country(country: str) -> str:
    return (country or "").strip().upper()


def _is_domestic_shipping(country: str) -> bool:
    return _normalized_country(country) in {"US", "USA", "UNITED STATES", "UNITED STATES OF AMERICA"}


def _shipping_quotes(subtotal_after_discount: Decimal, country: str) -> dict[str, dict]:
    subtotal_after_discount = max(subtotal_after_discount, Decimal("0.00"))
    domestic = _is_domestic_shipping(country)
    free_threshold = Decimal(str(getattr(settings, "FREE_SHIPPING_THRESHOLD", "75.00")))

    if domestic:
        standard_amount = (
            Decimal("0.00")
            if subtotal_after_discount >= free_threshold
            else Decimal(str(getattr(settings, "DOMESTIC_STANDARD_SHIPPING_RATE", "6.95")))
        )
        priority_amount = Decimal(str(getattr(settings, "DOMESTIC_PRIORITY_SHIPPING_RATE", "14.95")))
        return {
            "standard": {
                "label": "Standard Shipping",
                "description": "Tracked delivery in 4-7 business days.",
                "amount": standard_amount,
                "eta": "4-7 business days",
            },
            "priority": {
                "label": "Priority Shipping",
                "description": "Faster tracked delivery in 2-3 business days.",
                "amount": priority_amount,
                "eta": "2-3 business days",
            },
        }

    return {
        "standard": {
            "label": "Tracked International",
            "description": "Tracked delivery in 8-14 business days.",
            "amount": Decimal(str(getattr(settings, "INTERNATIONAL_STANDARD_SHIPPING_RATE", "18.00"))),
            "eta": "8-14 business days",
        },
        "priority": {
            "label": "International Express",
            "description": "Faster tracked delivery in 4-7 business days.",
            "amount": Decimal(str(getattr(settings, "INTERNATIONAL_EXPRESS_SHIPPING_RATE", "32.00"))),
            "eta": "4-7 business days",
        },
    }


def _shipping_choice_tuples(subtotal_after_discount: Decimal, country: str) -> list[tuple[str, str]]:
    quotes = _shipping_quotes(subtotal_after_discount, country)
    return [(code, quote["label"]) for code, quote in quotes.items()]


def shipping_method_display(order: Order) -> str:
    quotes = _shipping_quotes(order.subtotal, order.shipping_country)
    return quotes.get(order.shipping_method, quotes["standard"])["label"]


def shipping_delivery_estimate(order: Order) -> str:
    quotes = _shipping_quotes(order.subtotal, order.shipping_country)
    return quotes.get(order.shipping_method, quotes["standard"])["eta"]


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

    def _initial_checkout_data(self, request):
        initial = {
            "payment_provider": self._initial_payment_provider(),
            "shipping_method": "standard",
            "country": "US",
        }
        user = request.user
        if not user.is_authenticated or user.is_staff:
            return initial

        initial.update({
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
        })
        if getattr(user, "has_saved_address", None) and user.has_saved_address():
            initial.update({
                "address_line1": user.address_line1,
                "address_line2": user.address_line2,
                "city": user.city,
                "state": user.state,
                "postal_code": user.postal_code,
                "country": user.country or "US",
            })
        return initial

    def _checkout_context(self, form, items, subtotal, discount_amount=Decimal("0.00")):
        country = (
            form.data.get("country")
            if form.is_bound
            else form.initial.get("country", "US")
        ) or "US"
        selected_shipping_method = (
            form.data.get("shipping_method")
            if form.is_bound
            else form.initial.get("shipping_method", "standard")
        ) or "standard"
        adjusted_subtotal = max(subtotal - discount_amount, Decimal("0.00"))
        shipping_quotes = _shipping_quotes(subtotal, country)
        selected_quote = shipping_quotes.get(selected_shipping_method) or shipping_quotes["standard"]
        tax_rate = Decimal(str(getattr(settings, "TAX_RATE", 0.0)))
        tax_amount = (adjusted_subtotal * tax_rate).quantize(Decimal("0.01"))
        order_total = adjusted_subtotal + selected_quote["amount"] + tax_amount
        return {
            "form": form,
            "items": items,
            "subtotal": subtotal,
            "discount_amount": discount_amount,
            "shipping_quotes": [
                {"code": code, **quote}
                for code, quote in shipping_quotes.items()
            ],
            "selected_shipping_method": selected_shipping_method,
            "shipping_amount": selected_quote["amount"],
            "shipping_estimate": selected_quote["eta"],
            "tax_rate": tax_rate,
            "tax_rate_pct": (tax_rate * 100).normalize(),
            "tax_amount": tax_amount,
            "order_total": order_total,
            "stripe_enabled": is_stripe_enabled(),
            "paypal_enabled": is_paypal_enabled(),
        }

    def _initial_payment_provider(self) -> str:
        if is_stripe_enabled():
            return "stripe"
        if is_paypal_enabled():
            return "paypal"
        return "stripe"

    def _build_cart_items(self, request):
        """
        Return enriched cart items and subtotal, or ([], 0) if cart is empty/invalid.
        Warns the user if any items were removed or their quantity was reduced.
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
        removed_count = 0
        for pk_str, entry in raw.items():
            variant = variants_by_pk.get(pk_str)
            if variant is None:
                removed_count += 1
                continue
            stock = variant.available_stock
            requested_qty = entry["qty"]
            qty = min(requested_qty, stock)
            if qty <= 0:
                removed_count += 1
                continue
            if qty < requested_qty:
                messages.warning(
                    request,
                    f'Only {qty} of "{variant}" {"is" if qty == 1 else "are"} available; '
                    f"your quantity has been adjusted.",
                )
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

        if removed_count == 1:
            messages.warning(request, "1 item in your cart is no longer available and was removed.")
        elif removed_count > 1:
            messages.warning(
                request,
                f"{removed_count} items in your cart are no longer available and were removed.",
            )

        return items, subtotal

    def get(self, request):
        items, subtotal = self._build_cart_items(request)
        if not items:
            messages.warning(request, "Your cart is empty.")
            return redirect("storefront:cart")

        initial = self._initial_checkout_data(request)
        form = CheckoutForm(
            initial=initial,
            payment_choices=PAYMENT_PROVIDER_CHOICES,
            shipping_choices=_shipping_choice_tuples(subtotal, initial.get("country", "US")),
        )
        return render(request, self.template_name, self._checkout_context(form, items, subtotal))

    def post(self, request):
        items, subtotal = self._build_cart_items(request)
        if not items:
            messages.warning(request, "Your cart is empty.")
            return redirect("storefront:cart")

        form = CheckoutForm(
            request.POST,
            payment_choices=PAYMENT_PROVIDER_CHOICES,
            shipping_choices=_shipping_choice_tuples(subtotal, request.POST.get("country", "US")),
        )
        if not form.is_valid():
            return render(request, self.template_name, self._checkout_context(form, items, subtotal))

        d = form.cleaned_data
        payment_provider = d["payment_provider"]

        # ── Discount code ──────────────────────────────────────────────────
        discount_code_str = d.get("discount_code", "").strip().upper()
        discount_code_obj = None
        discount_amount = Decimal("0.00")
        if discount_code_str:
            try:
                discount_code_obj = DiscountCode.objects.get(code__iexact=discount_code_str)
                valid, msg = discount_code_obj.is_valid_for(subtotal=subtotal)
                if valid:
                    discount_amount = discount_code_obj.compute_discount(subtotal)
                else:
                    form.add_error("discount_code", msg)
                    return render(
                        request,
                        self.template_name,
                        self._checkout_context(form, items, subtotal, discount_amount=discount_amount),
                    )
            except DiscountCode.DoesNotExist:
                form.add_error("discount_code", "Invalid discount code.")
                return render(
                    request,
                    self.template_name,
                    self._checkout_context(form, items, subtotal, discount_amount=discount_amount),
                )

        if not is_payment_provider_enabled(payment_provider):
            provider_label = dict(PAYMENT_PROVIDER_CHOICES).get(payment_provider, payment_provider.title())
            form.add_error(
                "payment_provider",
                f"{provider_label} is not configured in this environment yet.",
            )
            messages.error(
                request,
                "That payment method is not configured yet. Add sandbox keys, then try again.",
            )
            return render(
                request,
                self.template_name,
                self._checkout_context(form, items, subtotal, discount_amount=discount_amount),
            )

        shipping_quote = _shipping_quotes(subtotal, d["country"]).get(
            d["shipping_method"],
            _shipping_quotes(subtotal, d["country"])["standard"],
        )
        # Compute tax on the discounted amount
        tax_rate = Decimal(str(getattr(settings, "TAX_RATE", 0.0)))
        taxable_amount = max(subtotal - discount_amount, Decimal("0.00"))
        tax_amount = (taxable_amount * tax_rate).quantize(Decimal("0.01"))

        # Capture an abandoned cart record so we can follow up if this order isn't paid
        customer_email = d["email"]
        cart_snapshot = [
            {
                "title": item["product"].title,
                "option_label": item.get("option_label", ""),
                "qty": item["qty"],
                "price": str(item["price"]),
                "variant_id": str(item["variant"].pk),
            }
            for item in items
        ]
        AbandonedCart.objects.update_or_create(
            email=customer_email,
            converted=False,
            defaults={"cart_snapshot": cart_snapshot},
        )

        # Create Order (status: pending_payment)
        order = Order.objects.create(
            status=OrderStatus.PENDING_PAYMENT,
            payment_provider=payment_provider,
            user=request.user if request.user.is_authenticated else None,
            customer_first_name=d["first_name"],
            customer_last_name=d["last_name"],
            customer_email=customer_email,
            customer_phone=d.get("phone", ""),
            shipping_address_line1=d["address_line1"],
            shipping_address_line2=d.get("address_line2", ""),
            shipping_city=d["city"],
            shipping_state=d["state"],
            shipping_postal_code=d["postal_code"],
            shipping_country=d["country"],
            shipping_method=d["shipping_method"],
            shipping_amount=shipping_quote["amount"],
            notes=d.get("notes", ""),
            subtotal=subtotal,
            discount_code_applied=discount_code_str,
            discount_amount=discount_amount,
            tax_rate=tax_rate,
            tax_amount=tax_amount,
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

        try:
            if payment_provider == "stripe":
                checkout_url = create_stripe_checkout(
                    order=order,
                    success_url=request.build_absolute_uri(reverse("checkout_success")),
                    cancel_url=request.build_absolute_uri(reverse("checkout_cancel")),
                )
                return redirect(checkout_url)

            return redirect("paypal_checkout")
        except Exception:
            logger.exception(
                "Failed to initialize %s checkout for order %s.",
                payment_provider,
                order.order_number,
            )
            messages.error(
                request,
                "We couldn't connect to our payment provider. Please try again or contact us.",
            )
            order.status = OrderStatus.FAILED
            order.save(update_fields=["status", "updated_at"])
            return render(
                request,
                self.template_name,
                self._checkout_context(form, items, subtotal, discount_amount=discount_amount),
            )


@method_decorator(ensure_csrf_cookie, name="dispatch")
class PayPalCheckoutView(View):
    template_name = "storefront/checkout_paypal.html"

    def get(self, request):
        order_pk = request.session.get(ORDER_SESSION_KEY)
        if not order_pk:
            messages.warning(request, "Start checkout again to continue with PayPal.")
            return redirect("checkout")

        order = get_object_or_404(Order.objects.prefetch_related("items"), pk=order_pk)
        if order.payment_provider != "paypal":
            return redirect("checkout")
        if order.status == OrderStatus.PAID:
            return redirect("order_confirmation", order_number=order.order_number)
        if not is_paypal_enabled():
            messages.error(request, "PayPal is not configured in this environment yet.")
            return redirect("checkout")

        return render(
            request,
            self.template_name,
            {
                "order": order,
                "paypal_client_id": settings.PAYPAL_CLIENT_ID,
            },
        )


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
        if order is None:
            session_id = request.GET.get("session_id", "").strip()
            if session_id:
                try:
                    order = Order.objects.prefetch_related("items").get(provider_order_id=session_id)
                except Order.DoesNotExist:
                    pass

        payment_confirmed = bool(order and order.status == OrderStatus.PAID)
        if payment_confirmed:
            save_cart(request, {})
            if ORDER_SESSION_KEY in request.session:
                del request.session[ORDER_SESSION_KEY]

        show_register_prompt = (
            payment_confirmed
            and order is not None
            and not request.user.is_authenticated
            and not request.session.get("hide_register_prompt", False)
        )
        return render(request, self.template_name, {
            "order": order,
            "payment_confirmed": payment_confirmed,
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
        # Guard against order number enumeration: only allow access if the
        # visitor owns this session's pending order, or is the authenticated
        # account holder, or is staff.
        session_order_pk = request.session.get(ORDER_SESSION_KEY)
        is_session_owner = session_order_pk == order.pk
        is_account_owner = (
            request.user.is_authenticated
            and order.user is not None
            and order.user_id == request.user.pk
        )
        if not (is_session_owner or is_account_owner or request.user.is_staff):
            from django.http import Http404
            raise Http404
        return render(request, self.template_name, {"order": order})


class ValidateDiscountView(View):
    def get(self, request):
        code = request.GET.get("code", "").strip()
        try:
            subtotal = Decimal(request.GET.get("subtotal", "0"))
        except Exception:
            subtotal = Decimal("0")

        if not code:
            return JsonResponse({"valid": False, "message": "Enter a discount code."})

        try:
            discount = DiscountCode.objects.get(code__iexact=code)
            valid, msg = discount.is_valid_for(subtotal=subtotal)
            if valid:
                discount_amount = discount.compute_discount(subtotal)
                total_after = subtotal - discount_amount
                return JsonResponse({
                    "valid": True,
                    "discount_amount": f"{discount_amount:.2f}",
                    "total_after_discount": f"{total_after:.2f}",
                    "message": f'Code applied — you save ${discount_amount:.2f}!',
                })
            return JsonResponse({"valid": False, "message": msg})
        except DiscountCode.DoesNotExist:
            return JsonResponse({"valid": False, "message": "Invalid discount code."})


class OrderLookupView(View):
    """Guest-friendly order lookup: find an order by email + order number."""

    template_name = "storefront/order_lookup.html"

    def get(self, request):
        return render(request, self.template_name)

    def post(self, request):
        email = request.POST.get("email", "").strip().lower()
        order_number = request.POST.get("order_number", "").strip().upper()
        error = None

        if not email or not order_number:
            error = "Please enter both your email address and order number."
        else:
            try:
                order = Order.objects.get(
                    customer_email__iexact=email,
                    order_number__iexact=order_number,
                )
                return redirect("order_confirmation", order_number=order.order_number)
            except Order.DoesNotExist:
                error = "No order found with that email and order number. Please check your details."

        return render(request, self.template_name, {"error": error, "email": email, "order_number": order_number})
