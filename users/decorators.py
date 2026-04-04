from functools import wraps

from django.conf import settings
from django.shortcuts import redirect


def staff_required(view_func):
    """
    Decorator for function-based views. Requires the user to be authenticated
    and is_staff=True. Unauthenticated users are sent to LOGIN_URL with ?next=.
    Authenticated non-staff users are sent to the not_authorized page.
    """
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect(f"{settings.LOGIN_URL}?next={request.path}")
        if not request.user.is_staff:
            return redirect("not_authorized")
        return view_func(request, *args, **kwargs)
    return wrapped
