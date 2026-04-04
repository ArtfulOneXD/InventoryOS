from django.views.generic import TemplateView


class NotAuthorizedView(TemplateView):
    template_name = "users/not_authorized.html"
