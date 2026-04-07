"""
Seed the real product catalogue for Lora's Treasures (11 products).

Wipes all existing products, then creates exactly the 11 items currently
in stock with confirmed prices and Cloudinary images linked.

Quantities start at 0 — update them through the dashboard.

Run:
    python manage.py seed_real_products
"""

from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from catalog.models import Category, Product, ProductStatus
from inventory.models import InventoryItem


PRODUCTS = [
    # ── Earrings ─────────────────────────────────────────────────────────────
    {
        "title": "Peacock Eye Earrings",
        "sku": "EAR-004",
        "category": "Earrings",
        "price": Decimal("20.00"),
        "image": "20251119_225721502_iOS_katwxl",
    },
    {
        "title": "White-Gold Earrings",
        "sku": "EAR-008",
        "category": "Earrings",
        "price": Decimal("20.00"),
        "image": "20251127_213841867_iOS_pgmbwo",
    },
    {
        "title": "Snowman Earrings",
        "sku": "EAR-007",
        "category": "Earrings",
        "price": Decimal("25.00"),
        "image": "20251215_042243601_iOS_pzy7am",
    },
    {
        "title": "Gingerbread Guy Earrings",
        "sku": "EAR-003",
        "category": "Earrings",
        "price": Decimal("25.00"),
        "image": "20251214_212636917_iOS_m6msv8",
    },
    {
        "title": "Gingerbread Guy Earrings (Mini)",
        "sku": "EAR-003B",
        "category": "Earrings",
        "price": Decimal("15.00"),
        "image": "20251214_050100127_iOS_ttkfqf",
    },
    {
        "title": "Red-White Santa Earrings",
        "sku": "EAR-005",
        "category": "Earrings",
        "price": Decimal("25.00"),
        "image": "20251215_041405920_iOS_gvwijs",
    },
    {
        "title": "Santa Earrings",
        "sku": "EAR-006",
        "category": "Earrings",
        "price": Decimal("25.00"),
        "image": "make_a_woman_wear_our_earrings_make_her_pose_as_a_earring_model_showcasing_the_yborsc",
    },
    # ── Bracelets ─────────────────────────────────────────────────────────────
    {
        "title": "Snake Bracelet",
        "sku": "BRA-SNK",
        "category": "Bracelets",
        "price": Decimal("30.00"),
        "image": "20251112_230426263_iOS_uovnny",
    },
    {
        "title": "Green Dragon Bracelet",
        "sku": "BRA-DRG-GRN",
        "category": "Bracelets",
        "price": Decimal("55.00"),
        "image": "nano-banana-2025-11-12T07-58-51_bvphba",
    },
    # ── Necklaces ─────────────────────────────────────────────────────────────
    {
        "title": "Snake Necklace",
        "sku": "NEC-SNK",
        "category": "Necklaces",
        "price": Decimal("50.00"),
        "image": "20251112_230426263_iOS_ugonmt",
    },
    {
        "title": "Black Peacock Eye Necklace",
        "sku": "NEC-PCK",
        "category": "Necklaces",
        "price": Decimal("75.00"),
        "image": "20251119_231054050_iOS_caycfz",
    },
]


class Command(BaseCommand):
    help = "Wipe existing products and seed the 11 real products for Lora's Treasures."

    def add_arguments(self, parser):
        parser.add_argument(
            "--confirm-delete",
            action="store_true",
            help="Confirm that all existing products and inventory should be deleted first.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not options["confirm_delete"]:
            raise CommandError(
                "This command deletes all existing products and inventory. "
                "Re-run with --confirm-delete if that is intentional."
            )

        InventoryItem.objects.all().delete()
        deleted, _ = Product.objects.all().delete()
        self.stdout.write(f"Deleted {deleted} existing product record(s).")

        for data in PRODUCTS:
            category, _ = Category.objects.get_or_create(
                name=data["category"],
                defaults={"slug": slugify(data["category"])},
            )

            product = Product.objects.create(
                title=data["title"],
                sku=data["sku"],
                slug=slugify(data["title"]),
                category=category,
                price=data["price"],
                status=ProductStatus.ACTIVE,
                image=data["image"],
                supplier=None,
                cost=None,
                materials="",
                size_details="",
                description="",
                is_one_of_a_kind=False,
            )

            # Signal creates InventoryItem automatically; ensure threshold is set.
            InventoryItem.objects.filter(product=product).update(low_stock_threshold=1)

        count = Product.objects.count()
        self.stdout.write(self.style.SUCCESS(f"Done. {count} products in database."))
