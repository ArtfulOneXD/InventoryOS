"""
Session-based cart helpers.

Cart structure in session['cart']:
    {
        "<variant_pk_str>": {
            "qty":          int,
            "price":        "25.00",          # Decimal snapshot as string
            "title":        "Peacock Eye Earrings — Blue",
            "product_id":   "<product_pk_str>",
            "variant_id":   "<variant_pk_str>",
            "option_label": "Blue",           # blank string if no option
        },
        ...
    }

Keys are str(variant.pk) (UUID strings) so they survive JSON serialisation.
"""

CART_KEY = "cart"
WISHLIST_KEY = "wishlist"


def _uses_persistent_store(request: object) -> bool:
    user = getattr(request, "user", None)
    return bool(user and user.is_authenticated and not user.is_staff)


def _variant_entry(variant, quantity: int) -> dict:
    title = variant.product.title
    if variant.option_label:
        title = f"{title} — {variant.option_label}"
    return {
        "qty": quantity,
        "price": str(variant.price),
        "title": title,
        "product_id": str(variant.product_id),
        "variant_id": str(variant.pk),
        "option_label": variant.option_label,
    }


def _merge_session_cart_into_db(request: object) -> None:
    session_cart = request.session.get(CART_KEY, {})
    if not session_cart or not _uses_persistent_store(request):
        return

    from storefront.models import PersistentCartItem

    variant_ids = list(session_cart.keys())
    existing = {
        str(item.variant_id): item
        for item in PersistentCartItem.objects.filter(
            user=request.user,
            variant_id__in=variant_ids,
        )
    }

    for variant_id, entry in session_cart.items():
        try:
            quantity = max(int(entry.get("qty", 0)), 0)
        except (TypeError, ValueError):
            quantity = 0
        if quantity <= 0:
            continue
        cart_item = existing.get(variant_id)
        if cart_item is None:
            PersistentCartItem.objects.create(
                user=request.user,
                variant_id=variant_id,
                quantity=quantity,
            )
        else:
            cart_item.quantity += quantity
            cart_item.save(update_fields=["quantity", "updated_at"])

    request.session[CART_KEY] = {}
    request.session.modified = True


def _db_cart_as_dict(request: object) -> dict:
    from storefront.models import PersistentCartItem

    _merge_session_cart_into_db(request)
    cart_items = (
        PersistentCartItem.objects.filter(user=request.user)
        .select_related("variant__product")
    )
    return {
        str(item.variant_id): _variant_entry(item.variant, item.quantity)
        for item in cart_items
    }


def get_cart(request: object) -> dict:
    if _uses_persistent_store(request):
        return _db_cart_as_dict(request)
    return request.session.get(CART_KEY, {})


def save_cart(request: object, cart: dict) -> None:
    if _uses_persistent_store(request):
        from storefront.models import PersistentCartItem

        normalized = {}
        for variant_id, entry in cart.items():
            try:
                quantity = int(entry.get("qty", 0))
            except (TypeError, ValueError):
                quantity = 0
            if quantity > 0:
                normalized[str(variant_id)] = quantity

        existing_items = {
            str(item.variant_id): item
            for item in PersistentCartItem.objects.filter(user=request.user)
        }
        existing_variant_ids = set(existing_items)
        desired_variant_ids = set(normalized)

        if existing_variant_ids - desired_variant_ids:
            PersistentCartItem.objects.filter(
                user=request.user,
                variant_id__in=list(existing_variant_ids - desired_variant_ids),
            ).delete()

        for variant_id, quantity in normalized.items():
            cart_item = existing_items.get(variant_id)
            if cart_item is None:
                PersistentCartItem.objects.create(
                    user=request.user,
                    variant_id=variant_id,
                    quantity=quantity,
                )
            elif cart_item.quantity != quantity:
                cart_item.quantity = quantity
                cart_item.save(update_fields=["quantity", "updated_at"])

        request.session[CART_KEY] = {}
        request.session.modified = True
        return

    request.session[CART_KEY] = cart
    request.session.modified = True


def cart_item_count(request: object) -> int:
    """Total number of individual items (sum of quantities)."""
    return sum(item["qty"] for item in get_cart(request).values())


# ── Wishlist ──────────────────────────────────────────────────────────────────

def _merge_session_wishlist_into_db(request: object) -> None:
    session_wishlist = set(request.session.get(WISHLIST_KEY, []))
    if not session_wishlist or not _uses_persistent_store(request):
        return

    from storefront.models import PersistentWishlistItem

    existing_variant_ids = set(
        PersistentWishlistItem.objects.filter(
            user=request.user,
            variant_id__in=list(session_wishlist),
        ).values_list("variant_id", flat=True)
    )
    new_variant_ids = session_wishlist - {str(variant_id) for variant_id in existing_variant_ids}
    PersistentWishlistItem.objects.bulk_create(
        [
            PersistentWishlistItem(user=request.user, variant_id=variant_id)
            for variant_id in new_variant_ids
        ],
        ignore_conflicts=True,
    )

    request.session[WISHLIST_KEY] = []
    request.session.modified = True


def get_wishlist(request: object) -> set:
    """Return the wishlist as a set of variant PK strings."""
    if _uses_persistent_store(request):
        from storefront.models import PersistentWishlistItem

        _merge_session_wishlist_into_db(request)
        return set(
            str(variant_id)
            for variant_id in PersistentWishlistItem.objects.filter(user=request.user)
            .values_list("variant_id", flat=True)
        )
    return set(request.session.get(WISHLIST_KEY, []))


def save_wishlist(request: object, wishlist: set) -> None:
    if _uses_persistent_store(request):
        from storefront.models import PersistentWishlistItem

        desired_variant_ids = {str(variant_id) for variant_id in wishlist}
        existing_variant_ids = set(
            str(variant_id)
            for variant_id in PersistentWishlistItem.objects.filter(user=request.user)
            .values_list("variant_id", flat=True)
        )

        if existing_variant_ids - desired_variant_ids:
            PersistentWishlistItem.objects.filter(
                user=request.user,
                variant_id__in=list(existing_variant_ids - desired_variant_ids),
            ).delete()

        PersistentWishlistItem.objects.bulk_create(
            [
                PersistentWishlistItem(user=request.user, variant_id=variant_id)
                for variant_id in (desired_variant_ids - existing_variant_ids)
            ],
            ignore_conflicts=True,
        )

        request.session[WISHLIST_KEY] = []
        request.session.modified = True
        return

    request.session[WISHLIST_KEY] = list(wishlist)
    request.session.modified = True


def is_in_wishlist(request: object, variant_pk_str: str) -> bool:
    return str(variant_pk_str) in get_wishlist(request)
