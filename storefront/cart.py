"""
Session-based cart helpers.

Cart structure in session['cart']:
    {
        "<product_pk_str>": {
            "qty":   int,
            "price": "25.00",   # Decimal snapshot as string
            "title": "Peacock Eye Earrings",
        },
        ...
    }

Keys are str(product.pk) (UUID strings) so they survive JSON serialisation.
"""

CART_KEY = "cart"


def get_cart(request: object) -> dict:
    return request.session.get(CART_KEY, {})


def save_cart(request: object, cart: dict) -> None:
    request.session[CART_KEY] = cart
    request.session.modified = True


def cart_item_count(request: object) -> int:
    """Total number of individual items (sum of quantities)."""
    return sum(item["qty"] for item in get_cart(request).values())
