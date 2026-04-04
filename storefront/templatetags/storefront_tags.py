from django import template

from storefront.cart import cart_item_count

register = template.Library()


@register.simple_tag
def cart_count(request):
    return cart_item_count(request)
