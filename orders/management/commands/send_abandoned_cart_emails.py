"""
Management command: send recovery emails for abandoned carts.

Run manually or via cron:
    python manage.py send_abandoned_cart_emails

Sends a single follow-up to carts that:
  - Were NOT converted to a paid order
  - Were created at least 1 hour ago (configurable via --min-age-hours)
  - Have not already received a recovery email
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.core.management.base import BaseCommand
from django.template.loader import render_to_string
from django.utils import timezone

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Send recovery emails for abandoned carts."

    def add_arguments(self, parser):
        parser.add_argument(
            "--min-age-hours",
            type=float,
            default=1.0,
            help="Only send emails for carts abandoned at least this many hours ago (default: 1).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print what would be sent without actually sending.",
        )

    def handle(self, *args, **options):
        from orders.models import AbandonedCart

        min_age = timedelta(hours=options["min_age_hours"])
        cutoff = timezone.now() - min_age

        carts = AbandonedCart.objects.filter(
            converted=False,
            recovery_sent_at__isnull=True,
            created_at__lte=cutoff,
        ).order_by("created_at")

        shop_url = getattr(settings, "SITE_URL", "https://lorastreasures.com") + "/shop/"
        from_email = settings.DEFAULT_FROM_EMAIL

        sent = 0
        for cart in carts:
            context = {
                "cart_items": cart.cart_snapshot,
                "shop_url": shop_url,
                "unsubscribe_url": shop_url,  # placeholder
            }
            subject = "You left something behind at Lora's Treasures"
            text_body = render_to_string("email/abandoned_cart.txt", context)
            html_body = render_to_string("email/abandoned_cart.html", context)

            if options["dry_run"]:
                self.stdout.write(f"[DRY RUN] Would send to {cart.email}")
            else:
                try:
                    msg = EmailMultiAlternatives(
                        subject=subject,
                        body=text_body,
                        from_email=from_email,
                        to=[cart.email],
                    )
                    msg.attach_alternative(html_body, "text/html")
                    msg.send()
                    cart.recovery_sent_at = timezone.now()
                    cart.save(update_fields=["recovery_sent_at"])
                    sent += 1
                    logger.info("Abandoned cart recovery email sent to %s.", cart.email)
                except Exception:
                    logger.exception("Failed to send abandoned cart email to %s.", cart.email)

        self.stdout.write(
            self.style.SUCCESS(
                f"{'[DRY RUN] ' if options['dry_run'] else ''}"
                f"Processed {carts.count()} cart(s). Sent: {sent}."
            )
        )
