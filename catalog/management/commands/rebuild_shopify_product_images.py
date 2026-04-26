from pathlib import Path

import cloudinary.api
from cloudinary.exceptions import NotFound
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.management.commands.import_shopify_csv import (
    Command as ShopifyImportCommand,
    _product_rows_from_csv,
)
from catalog.models import Product


PROTECTED_FOLDER_TERMS = ("snake", "dragon")


def _asset_folder_for_product(product: Product) -> str:
    if product.cloudinary_folder:
        return product.cloudinary_folder
    category_name = product.category.name if product.category else "Uncategorized"
    return f"Assets/{category_name}/{product.title}"


class Command(BaseCommand):
    help = (
        "Delete existing Cloudinary assets and ProductImage rows for specific Shopify-imported "
        "products, then rebuild them from the CSV using the current folder rules."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--slug",
            nargs="+",
            required=True,
            help="One or more product slugs to rebuild.",
        )
        parser.add_argument(
            "--path",
            type=str,
            default="products_export_1 (1)_grouped.csv",
            help="Path to the Shopify CSV export.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview deletes and rebuilds without making changes.",
        )

    def handle(self, *args, **options):
        slugs = options["slug"]
        csv_path = Path(options["path"]).resolve()
        dry_run = options["dry_run"]

        if not csv_path.exists():
            raise CommandError(f"CSV file not found: {csv_path}")

        grouped_rows = _product_rows_from_csv(csv_path)
        importer = ShopifyImportCommand()

        products = {
            product.slug: product
            for product in Product.objects.prefetch_related("images", "variants").filter(slug__in=slugs)
        }
        missing = [slug for slug in slugs if slug not in products]
        if missing:
            raise CommandError(f"No product found for slug(s): {', '.join(missing)}")

        rebuilt = 0
        skipped = 0
        for slug in slugs:
            product = products[slug]
            folder = _asset_folder_for_product(product)
            if any(term in folder.lower() for term in PROTECTED_FOLDER_TERMS):
                self.stdout.write(
                    self.style.WARNING(
                        f"Skipping protected folder for {slug}: {folder}"
                    )
                )
                skipped += 1
                continue

            rows = grouped_rows.get(slug)
            if not rows:
                raise CommandError(f"No CSV rows found for slug '{slug}'.")

            payload = importer._build_product_payload(slug, rows)
            public_ids = self._list_product_public_ids(folder)

            self.stdout.write(
                f"{slug}: delete {len(public_ids)} asset(s), rebuild {len(payload['image_urls'])} image(s)"
            )
            if dry_run:
                rebuilt += 1
                continue

            self._delete_product_assets(folder, public_ids)
            self._reset_product_images(product)
            importer._import_images(product, payload["image_urls"])
            rebuilt += 1

        if dry_run:
            self.stdout.write(self.style.SUCCESS("Dry run complete. No changes made."))
            return

        self.stdout.write(
            self.style.SUCCESS(f"Rebuild complete. {rebuilt} rebuilt, {skipped} skipped.")
        )

    def _list_product_public_ids(self, folder: str) -> list[str]:
        try:
            result = cloudinary.api.resources_by_asset_folder(folder, max_results=500)
        except NotFound:
            return []
        return [resource["public_id"] for resource in result.get("resources", [])]

    def _delete_product_assets(self, folder: str, public_ids: list[str]) -> None:
        if public_ids:
            cloudinary.api.delete_resources(public_ids)

        subfolders = sorted(
            {
                public_id.rsplit("/", 1)[0]
                for public_id in public_ids
                if "/" in public_id
            },
            key=lambda value: value.count("/"),
            reverse=True,
        )
        for subfolder in subfolders:
            if subfolder == folder:
                continue
            try:
                cloudinary.api.delete_folder(subfolder)
            except Exception:
                pass
        try:
            cloudinary.api.delete_folder(folder)
        except Exception:
            pass

    @transaction.atomic
    def _reset_product_images(self, product: Product) -> None:
        product.images.all().delete()
        product.image = None
        product.cloudinary_folder = ""
        product.save(update_fields=["image", "cloudinary_folder", "updated_at"])
