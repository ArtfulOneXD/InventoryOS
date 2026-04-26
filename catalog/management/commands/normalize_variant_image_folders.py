import cloudinary.api
import cloudinary.uploader
from django.core.management.base import BaseCommand, CommandError

from catalog.image_services import _raw_pid, get_variant_cloudinary_folder
from catalog.models import Product


def _public_id(value) -> str:
    if isinstance(value, str):
        return value
    return _raw_pid(value)


class Command(BaseCommand):
    help = (
        "Move variant-linked ProductImage assets into Cloudinary variant subfolders "
        "for products that should not keep images in the top-level product folder."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--slug",
            nargs="+",
            required=True,
            help="One or more product slugs to normalize.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview folder moves without changing Cloudinary or the database.",
        )

    def handle(self, *args, **options):
        slugs = options["slug"]
        dry_run = options["dry_run"]
        total_moved = 0
        total_skipped = 0

        products = {
            product.slug: product
            for product in Product.objects.prefetch_related("images", "variants").filter(slug__in=slugs)
        }
        missing = [slug for slug in slugs if slug not in products]
        if missing:
            raise CommandError(f"No product found for slug(s): {', '.join(missing)}")

        for slug in slugs:
            product = products[slug]
            self.stdout.write(self.style.NOTICE(f"Normalizing {slug}"))

            moved = 0
            skipped = 0
            product_folder = product.cloudinary_folder or (
                f"Assets/{product.category.name if product.category else 'Uncategorized'}/{product.title}"
            )
            existing_remote_pids = set()
            try:
                result = cloudinary.api.resources_by_asset_folder(product_folder, max_results=500)
                existing_remote_pids = {item["public_id"] for item in result.get("resources", [])}
            except Exception:
                existing_remote_pids = set()

            for image in product.images.select_related("variant").order_by("display_order", "created_at"):
                if image.variant_id is None:
                    skipped += 1
                    self.stdout.write(
                        self.style.WARNING(
                            f"Skipping unassigned image {_raw_pid(image.image)} because it is not linked to a variant."
                        )
                    )
                    continue

                current_pid = _raw_pid(image.image)
                target_folder = get_variant_cloudinary_folder(product, image.variant)
                if not target_folder:
                    skipped += 1
                    continue

                filename = current_pid.rsplit("/", 1)[-1]
                target_pid = f"{target_folder}/{filename}"
                if current_pid == target_pid:
                    skipped += 1
                    continue

                self.stdout.write(f"{current_pid} -> {target_pid}")
                if dry_run:
                    continue

                try:
                    cloudinary.uploader.rename(
                        current_pid,
                        target_pid,
                        overwrite=False,
                        invalidate=False,
                    )
                except Exception:
                    # If a previous run already moved the asset in Cloudinary,
                    # accept that state and just repair the DB pointer.
                    if target_pid not in existing_remote_pids:
                        raise
                image.image = target_pid
                image.save(update_fields=["image", "updated_at"])
                existing_remote_pids.discard(current_pid)
                existing_remote_pids.add(target_pid)

                if product.image and _public_id(product.image) == current_pid:
                    product.image = target_pid
                    product.save(update_fields=["image", "updated_at"])

                moved += 1

            total_moved += moved
            total_skipped += skipped

        if dry_run:
            self.stdout.write(self.style.SUCCESS("Dry run complete. No changes made."))
            return

        self.stdout.write(
            self.style.SUCCESS(
                f"Normalization complete. {total_moved} moved, {total_skipped} skipped."
            )
        )
