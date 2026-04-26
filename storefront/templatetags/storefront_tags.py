from django import template

from storefront.cart import cart_item_count, is_in_wishlist

register = template.Library()


@register.simple_tag
def cart_count(request):
    return cart_item_count(request)


@register.simple_tag
def in_wishlist(request, variant_pk):
    return is_in_wishlist(request, str(variant_pk))
