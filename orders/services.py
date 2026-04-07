from .models import Order


def link_guest_orders(user) -> int:
    """
    Silently attach any existing guest orders that share the user's email.
    Called after login and after registration.
    Returns the number of orders linked.
    """
    return Order.objects.filter(
        customer_email__iexact=user.email,
        user__isnull=True,
    ).update(user=user)
