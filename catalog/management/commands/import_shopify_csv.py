import csv
import hashlib
import html
import re
from collections import OrderedDict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

import cloudinary.uploader
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.html import strip_tags
from django.utils.text import slugify

from catalog.image_services import get_variant_cloudinary_folder
from catalog.models import Category, Product, ProductImage, ProductStatus, ProductVariant, Supplier
from inventory.models import InventoryItem


CATEGORY_PREFIXES = {
    "Bracelets": "BRA",
    "Earrings": "EAR",
    "Necklaces": "NEC",
    "Sets": "SET",
    "Ties and Scarves": "TIE",
    "Custom Orders / Services": "CUS",
    "Beadwork / Other Jewelry": "BDW",
    "Figurines": "FIG",
    "Chokers": "CHO",
    "Exclusive Pieces": "EXC",
}


@dataclass
class VariantPayload:
    key: tuple[str, str]
    sku: str
    option_label: str
    option_type: str
    price: Decimal
    quantity: int


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(strip_tags(value or ""))).strip()


def _cloudinary_folder_part(value: str) -> str:
    cleaned = (value or "").strip()
    cleaned = cleaned.replace("&", "and")
    cleaned = cleaned.replace("/", "-")
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"[^A-Za-z0-9 ()\"'+._-]", "", cleaned)
    return cleaned.strip().strip(".")


def _stable_suffix(value: str, length: int = 6) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:length].upper()


def _product_slug(handle: str) -> str:
    base = slugify(handle) or "product"
    if len(base) <= 50:
        return base
    suffix = _stable_suffix(handle, length=6).lower()
    head = base[: 50 - 1 - len(suffix)].rstrip("-")
    return f"{head}-{suffix}"


def _category_prefix(category_name: str) -> str:
    return CATEGORY_PREFIXES.get(category_name, "PRD")


def _parent_sku(category_name: str, handle: str) -> str:
    normalized = re.sub(r"[^A-Z0-9]+", "-", handle.upper()).strip("-")
    normalized = normalized[:20] or "ITEM"
    return f"{_category_prefix(category_name)}-{normalized}-{_stable_suffix(handle)}"


def _variant_sku(parent_sku: str, option_label: str) -> str:
    if not option_label:
        return parent_sku
    normalized = re.sub(r"[^A-Z0-9]+", "-", option_label.upper()).strip("-")
    normalized = normalized[:20] or "OPT"
    return f"{parent_sku}-{normalized}-{_stable_suffix(option_label)}"


def _parse_decimal(value: str, default: str = "0.00") -> Decimal:
    raw = (value or "").strip()
    if not raw:
        raw = default
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return Decimal(default)


def _parse_int(value: str) -> int:
    raw = (value or "").strip()
    if not raw:
        return 0
    try:
        return max(int(float(raw)), 0)
    except (TypeError, ValueError):
        return 0


def _row_option_values(row: dict) -> list[str]:
    values = []
    for idx in (1, 2, 3):
        value = (row.get(f"Option{idx} Value") or "").strip()
        if value and value.lower() != "default title":
            values.append(value)
    return values


def _row_option_names(row: dict) -> list[str]:
    names = []
    for idx in (1, 2, 3):
        name = (row.get(f"Option{idx} Name") or "").strip()
        if name and name.lower() != "title":
            names.append(name)
    return names


def _product_rows_from_csv(path: Path) -> OrderedDict[str, list[dict]]:
    groups: OrderedDict[str, list[dict]] = OrderedDict()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            groups.setdefault(row["Handle"], []).append(row)
    return groups


class Command(BaseCommand):
    help = "Import products from a Shopify CSV into InventoryOS products, variants, and images."

    def add_arguments(self, parser):
        parser.add_argument(
            "--path",
            type=str,
            default="products_export_1 (1)_grouped.csv",
            help="Path to the Shopify CSV export.",
        )
        parser.add_argument(
            "--category-clean",
            type=str,
            help="Import only products whose titled row has this Category Clean value.",
        )
        parser.add_argument(
            "--slug",
            nargs="+",
            help="Import only the specified product slug(s)/Shopify handle(s).",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Maximum number of products to import. 0 means no limit.",
        )
        parser.add_argument(
            "--import-images",
            action="store_true",
            help="Upload Shopify image URLs into Cloudinary and create ProductImage records.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview what would be imported without writing to the database.",
        )

    def handle(self, *args, **options):
        csv_path = Path(options["path"]).resolve()
        target_category = (options.get("category_clean") or "").strip()
        target_slugs = options.get("slug") or []
        limit = max(options["limit"], 0)
        import_images = options["import_images"]
        dry_run = options["dry_run"]

        if not csv_path.exists():
            raise CommandError(f"CSV file not found: {csv_path}")

        if not target_category and not target_slugs:
            raise CommandError("Provide either --category-clean or --slug.")

        grouped_rows = _product_rows_from_csv(csv_path)
        selected = self._select_handles(grouped_rows, target_category, target_slugs, limit)
        if not selected:
            raise CommandError("No matching products found for the requested category/limit.")

        self.stdout.write(
            f"Selected {len(selected)} product(s) from {csv_path.name}."
        )

        created = updated = image_count = 0
        for index, (handle, rows) in enumerate(selected, start=1):
            payload = self._build_product_payload(handle, rows)
            self.stdout.write(
                f"[{index}/{len(selected)}] {payload['title']} [{handle}] "
                f"variants={len(payload['variants'])} images={len(payload['image_urls'])}"
            )

            if dry_run:
                continue

            result = self._upsert_product(payload, import_images=import_images)
            created += int(result["created"])
            updated += int(not result["created"])
            image_count += result["images_imported"]

        if dry_run:
            self.stdout.write(self.style.SUCCESS("Dry run complete. No database changes made."))
            return

        self.stdout.write(
            self.style.SUCCESS(
                f"Import complete. {created} created, {updated} updated, {image_count} images imported."
            )
        )

    def _select_handles(
        self,
        grouped_rows: OrderedDict[str, list[dict]],
        target_category: str,
        target_slugs: list[str],
        limit: int,
    ) -> list[tuple[str, list[dict]]]:
        selected = []
        slug_filter = set(target_slugs)
        for handle, rows in grouped_rows.items():
            titled_row = next((row for row in rows if (row.get("Title") or "").strip()), rows[0])
            if slug_filter and handle not in slug_filter:
                continue
            if target_category and (titled_row.get("Category Clean") or "").strip() != target_category:
                continue
            selected.append((handle, rows))
            if limit and len(selected) >= limit:
                break
        return selected

    def _build_product_payload(self, handle: str, rows: list[dict]) -> dict:
        titled_row = next((row for row in rows if (row.get("Title") or "").strip()), rows[0])
        title = (titled_row.get("Title") or "").strip() or handle.replace("-", " ").title()
        description = _clean_text(titled_row.get("Body (HTML)", ""))
        supplier_name = (titled_row.get("Vendor") or "").strip()
        product_price = _parse_decimal(titled_row.get("Variant Price"), default="0.00")
        status = self._map_status(titled_row.get("Status"))
        category_name = (titled_row.get("Category Clean") or "").strip()
        try:
            category = Category.objects.get(name=category_name)
        except Category.DoesNotExist as exc:
            raise CommandError(
                f"Category '{category_name}' from CSV does not exist in the database."
            ) from exc
        parent_sku = _parent_sku(category.name, handle)
        variants = self._build_variants(parent_sku, rows, fallback_price=product_price)
        image_urls = self._build_image_payload(rows)

        return {
            "handle": handle,
            "slug": _product_slug(handle),
            "title": title,
            "description": description,
            "category": category,
            "supplier_name": supplier_name,
            "price": variants[0].price if variants else product_price,
            "status": status,
            "sku": parent_sku,
            "variants": variants,
            "image_urls": image_urls,
            "option_name": variants[0].option_type if variants else "",
        }

    def _build_variants(
        self,
        parent_sku: str,
        rows: list[dict],
        fallback_price: Decimal,
    ) -> list[VariantPayload]:
        variants: OrderedDict[tuple[str, str], VariantPayload] = OrderedDict()
        for row in rows:
            option_values = _row_option_values(row)
            option_names = _row_option_names(row)
            option_label = " / ".join(option_values)
            option_type = " / ".join(option_names)
            price = _parse_decimal(row.get("Variant Price"), default=str(fallback_price))
            quantity = _parse_int(row.get("Variant Inventory Qty"))

            has_variant_data = bool(option_label or row.get("Variant Price") or row.get("Variant Inventory Qty"))
            if not has_variant_data:
                continue

            key = (option_label, option_type)
            if key in variants:
                continue

            variants[key] = VariantPayload(
                key=key,
                sku=_variant_sku(parent_sku, option_label),
                option_label=option_label,
                option_type=option_type,
                price=price,
                quantity=quantity,
            )

        if not variants:
            variants[("", "")] = VariantPayload(
                key=("", ""),
                sku=parent_sku,
                option_label="",
                option_type="",
                price=fallback_price,
                quantity=0,
            )

        return list(variants.values())

    def _build_image_payload(self, rows: list[dict]) -> list[dict]:
        images: OrderedDict[str, dict] = OrderedDict()
        last_variant_label = ""
        for row in rows:
            option_label = " / ".join(_row_option_values(row))
            if option_label:
                last_variant_label = option_label
            inferred_label = option_label or last_variant_label
            for field in ("Image Src", "Variant Image"):
                url = (row.get(field) or "").strip()
                if not url:
                    continue
                entry = images.setdefault(
                    url,
                    {
                        "url": url,
                        "variant_label": inferred_label,
                    },
                )
                if not entry["variant_label"] and inferred_label:
                    entry["variant_label"] = inferred_label
        return list(images.values())

    def _map_status(self, raw_status: str) -> str:
        status = (raw_status or "").strip().lower()
        mapping = {
            "active": ProductStatus.ACTIVE,
            "archived": ProductStatus.ARCHIVED,
            "draft": ProductStatus.DRAFT,
        }
        return mapping.get(status, ProductStatus.DRAFT)

    @transaction.atomic
    def _upsert_product(self, payload: dict, import_images: bool) -> dict:
        supplier = None
        if payload["supplier_name"]:
            supplier, _ = Supplier.objects.get_or_create(
                name=payload["supplier_name"],
                defaults={"email": "", "phone": "", "website": "", "notes": ""},
            )

        product_defaults = {
            "title": payload["title"],
            "sku": payload["sku"],
            "category": payload["category"],
            "supplier": supplier,
            "description": payload["description"],
            "materials": "",
            "size_details": "",
            "price": payload["price"],
            "status": payload["status"],
            "option_name": payload["option_name"],
            "option_value": "",
            "color": "",
            "size": "",
            "barcode": "",
            "cost": None,
            "is_one_of_a_kind": False,
        }
        product, created = Product.objects.update_or_create(
            slug=payload["slug"],
            defaults=product_defaults,
        )

        desired_variants = payload["variants"]
        default_variant = product.variants.filter(is_default=True).first()
        if default_variant is None:
            default_variant = ProductVariant.objects.create(
                product=product,
                sku=payload["sku"],
                price=payload["price"],
                option_label="",
                option_type="",
                is_active=True,
                is_default=True,
            )

        existing_by_sku = {variant.sku: variant for variant in product.variants.all()}
        primary_variant = self._sync_variant(
            variant=default_variant,
            payload=desired_variants[0],
            is_default=True,
        )

        for variant_payload in desired_variants[1:]:
            variant = existing_by_sku.get(variant_payload.sku)
            if variant is None:
                variant = ProductVariant(product=product)
            self._sync_variant(variant=variant, payload=variant_payload, is_default=False)

        self._sync_product_inventory(product, primary_variant, desired_variants[0].quantity)

        for variant_payload in desired_variants[1:]:
            variant = product.variants.get(sku=variant_payload.sku)
            InventoryItem.objects.update_or_create(
                variant=variant,
                defaults={
                    "product": None,
                    "quantity_available": variant_payload.quantity,
                    "low_stock_threshold": 0,
                },
            )

        images_imported = 0
        if import_images and not product.images.exists():
            images_imported = self._import_images(product, payload["image_urls"])

        return {"created": created, "images_imported": images_imported}

    def _sync_variant(
        self,
        variant: ProductVariant,
        payload: VariantPayload,
        is_default: bool,
    ) -> ProductVariant:
        variant.sku = payload.sku
        variant.price = payload.price
        variant.option_label = payload.option_label
        variant.option_type = payload.option_type
        variant.is_active = True
        variant.is_default = is_default
        variant.save()
        return variant

    def _sync_product_inventory(self, product: Product, primary_variant: ProductVariant, quantity: int) -> None:
        inventory_item, _ = InventoryItem.objects.get_or_create(product=product)
        if inventory_item.variant_id != primary_variant.id:
            inventory_item.variant = primary_variant
        inventory_item.quantity_available = quantity
        inventory_item.low_stock_threshold = 0
        inventory_item.save(update_fields=["variant", "quantity_available", "low_stock_threshold", "updated_at"])

    def _import_images(self, product: Product, image_payloads: list[dict]) -> int:
        if not image_payloads:
            return 0

        category_part = _cloudinary_folder_part(product.category.name if product.category else "Uncategorized")
        product_part = _cloudinary_folder_part(product.title)
        product_folder = f"Assets/{category_part}/{product_part}"
        variants_by_label = {
            variant.option_label: variant
            for variant in product.variants.all()
            if variant.option_label
        }
        has_non_default_variants = product.variants.exclude(option_label="").exists()

        imported = 0
        first_public_id = ""
        for index, image_payload in enumerate(image_payloads):
            target_variant = variants_by_label.get(image_payload["variant_label"])
            folder = product_folder
            if has_non_default_variants and target_variant is not None:
                variant_part = _cloudinary_folder_part(target_variant.option_label)
                folder = f"{product_folder}/{variant_part}"

            result = cloudinary.uploader.upload(
                image_payload["url"],
                folder=folder,
                use_filename=True,
                unique_filename=True,
                overwrite=False,
            )
            public_id = result["public_id"]
            if not first_public_id:
                first_public_id = public_id

            ProductImage.objects.create(
                product=product,
                image=public_id,
                is_primary=index == 0,
                display_order=index,
                alt_text=product.title,
                variant=target_variant,
            )
            imported += 1

        save_fields = []
        if first_public_id and not product.image:
            product.image = first_public_id
            save_fields.append("image")
        if product_folder != product.cloudinary_folder:
            product.cloudinary_folder = product_folder
            save_fields.append("cloudinary_folder")
        if save_fields:
            save_fields.append("updated_at")
            product.save(update_fields=save_fields)

        return imported
