from django.core.management.base import BaseCommand

from catalog.image_services import sync_images_from_cloudinary
from catalog.models import Product


class Command(BaseCommand):
    help = "Import all images from each product's Cloudinary folder into ProductImage records."

    def add_arguments(self, parser):
        parser.add_argument(
            "--slug",
            type=str,
            help="Only sync this product slug (e.g. --slug black-peacock-eye-necklace)",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print what would be synced without making changes.",
        )

    def handle(self, *args, **options):
        slug = options.get("slug")
        dry_run = options.get("dry_run")

        qs = Product.objects.select_related("category").prefetch_related("images")
        if slug:
            qs = qs.filter(slug=slug)
            if not qs.exists():
                self.stderr.write(f"No product found with slug '{slug}'")
                return

        total_imported = 0
        total_skipped = 0

        for product in qs:
            if dry_run:
                from catalog.image_services import _resolve_cloudinary_folder
                folder = _resolve_cloudinary_folder(product)
                self.stdout.write(f"  [dry-run] {product.title} → folder: {folder or '(unknown)'}")
                continue

            try:
                result = sync_images_from_cloudinary(product)
                n = result["imported"]
                s = result["skipped"]
                folder = result["folder"]
                total_imported += n
                total_skipped += s
                if n or s:
                    self.stdout.write(
                        f"  {product.title}: {n} imported, {s} skipped  [{folder}]"
                    )
                else:
                    self.stdout.write(
                        self.style.WARNING(f"  {product.title}: no images found in Cloudinary [{folder}]")
                    )
            except Exception as exc:
                self.stderr.write(f"  ERROR {product.title}: {exc}")

        if not dry_run:
            self.stdout.write(
                self.style.SUCCESS(
                    f"\nDone. {total_imported} images imported, {total_skipped} already existed."
                )
            )
