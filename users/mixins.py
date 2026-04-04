from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect


class StaffRequiredMixin(LoginRequiredMixin):
    """
    Mixin for class-based views. Requires the user to be authenticated and
    is_staff=True. Unauthenticated users are sent to LOGIN_URL (via
    LoginRequiredMixin). Authenticated non-staff users are sent to the
    not_authorized page.
    """

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not request.user.is_staff:
            return redirect("not_authorized")
        return super().dispatch(request, *args, **kwargs)
