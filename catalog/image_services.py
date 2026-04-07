import cloudinary.api
import cloudinary.uploader
from cloudinary.exceptions import AlreadyExists, NotFound
from django.db import transaction

from .models import ProductImage


def _raw_pid(image_field) -> str:
    """
    Return the full Cloudinary public_id as stored in the database.

    The Cloudinary Python SDK parses '.' in a public_id as a format separator:
        public_id = 'some_name'
        format    = 'everything_after_the_dot'
    So str(CloudinaryResource) returns only the part before the first dot,
    silently losing the rest.  This helper reconstructs the original string.
    """
    if image_field is None:
        return ""
    pid = image_field.public_id or ""
    fmt = getattr(image_field, "format", None) or ""
    if fmt:
        return f"{pid}.{fmt}"
    return pid


def _clean_folder_part(value) -> str:
    return str(value or "").strip().strip("/")


def get_product_cloudinary_folder(product) -> str:
    if product.cloudinary_folder:
        return _clean_folder_part(product.cloudinary_folder)

    category_name = product.category.name if product.category else "Uncategorized"
    folder = f"Assets/{category_name}/{product.title}"
    product.cloudinary_folder = folder
    product.save(update_fields=["cloudinary_folder", "updated_at"])
    return folder


def get_variant_cloudinary_folder(product, variant) -> str:
    label = _clean_folder_part(variant.option_label)
    if not label:
        return ""
    return f"{get_product_cloudinary_folder(product)}/{label}"


def ensure_variant_cloudinary_folder(product, variant) -> str:
    folder = get_variant_cloudinary_folder(product, variant)
    if not folder:
        return ""

    current = []
    for part in folder.split("/"):
        part = _clean_folder_part(part)
        if not part:
            continue
        current.append(part)
        path = "/".join(current)
        try:
            cloudinary.api.create_folder(path)
        except AlreadyExists:
            continue

    return folder


def list_variant_cloudinary_folders(product) -> list[dict]:
    parent_folder = get_product_cloudinary_folder(product)
    try:
        result = cloudinary.api.subfolders(parent_folder, max_results=500)
    except NotFound:
        return []
    except Exception as exc:
        raise RuntimeError(f"Cloudinary folder lookup failed: {exc}") from exc

    folders = []
    for folder in result.get("folders", []):
        name = _clean_folder_part(folder.get("name"))
        path = _clean_folder_part(folder.get("path")) or f"{parent_folder}/{name}"
        if name and path:
            folders.append({"name": name, "path": path})
    return folders


def cloudinary_folder_has_images(folder) -> bool:
    if not folder:
        return False
    try:
        result = cloudinary.api.resources_by_asset_folder(folder, max_results=1)
    except NotFound:
        return False
    except Exception as exc:
        raise RuntimeError(f"Cloudinary folder lookup failed: {exc}") from exc
    return bool(result.get("resources", []))


def add_product_image(product, file, alt_text=""):
    """
    Upload file to Cloudinary under Assets/{category}/{title}/ and create a
    ProductImage record.  Sets is_primary=True if this is the first image.
    Also keeps product.image (fallback field) populated with the first image's
    public_id if it is currently blank.
    """
    category_name = product.category.name if product.category else "Uncategorized"
    folder = f"Assets/{category_name}/{product.title}"

    result = cloudinary.uploader.upload(
        file,
        folder=folder,
        use_filename=True,
        unique_filename=True,
        overwrite=False,
    )
    public_id = result["public_id"]

    existing_count = product.images.count()
    is_first = existing_count == 0

    img = ProductImage.objects.create(
        product=product,
        image=public_id,
        alt_text=alt_text,
        is_primary=is_first,
        display_order=existing_count,
    )

    # Keep product.image (fallback) and cloudinary_folder up to date.
    save_fields = []
    if is_first or not product.image:
        product.image = public_id
        save_fields.append("image")
    if not product.cloudinary_folder:
        product.cloudinary_folder = folder
        save_fields.append("cloudinary_folder")
    if save_fields:
        save_fields.append("updated_at")
        product.save(update_fields=save_fields)

    return img


def set_primary_image(image_id, product):
    """
    Make image_id the primary image for product.
    Atomically clears is_primary on all siblings, sets it on the target,
    and syncs product.image to the new primary public_id.
    Raises ValueError if the image doesn't belong to the product.
    """
    try:
        img = product.images.get(pk=image_id)
    except ProductImage.DoesNotExist:
        raise ValueError("Image does not belong to this product.")

    with transaction.atomic():
        if img.variant_id:
            product.images.filter(variant_id=img.variant_id).update(is_primary=False)
        else:
            product.images.filter(variant__isnull=True).update(is_primary=False)
        img.is_primary = True
        img.save(update_fields=["is_primary"])
        if not img.variant_id:
            product.image = _raw_pid(img.image)
            product.save(update_fields=["image", "updated_at"])

    return img


def set_secondary_image(image_id, product):
    """
    Make image_id the secondary (pinned position-2) image for product.
    Atomically clears is_secondary on all siblings, sets it on the target.
    Raises ValueError if the image doesn't belong to the product.
    """
    try:
        img = product.images.get(pk=image_id)
    except ProductImage.DoesNotExist:
        raise ValueError("Image does not belong to this product.")

    with transaction.atomic():
        if img.variant_id:
            product.images.filter(variant_id=img.variant_id).update(is_secondary=False)
        else:
            product.images.filter(variant__isnull=True).update(is_secondary=False)
        img.is_secondary = True
        img.save(update_fields=["is_secondary"])

    return img


def delete_product_image(image_id, product):
    """
    Delete the ProductImage record (Cloudinary asset is intentionally kept).
    If the deleted image was primary, promotes the next image by display_order.
    If no images remain, clears product.image.
    Raises ValueError if the image doesn't belong to the product.
    """
    try:
        img = product.images.get(pk=image_id)
    except ProductImage.DoesNotExist:
        raise ValueError("Image does not belong to this product.")

    was_primary = img.is_primary
    img.delete()

    if was_primary:
        next_img = product.images.order_by("display_order", "created_at").first()
        if next_img:
            next_img.is_primary = True
            next_img.save(update_fields=["is_primary"])
            product.image = _raw_pid(next_img.image)
        else:
            product.image = None
        product.save(update_fields=["image", "updated_at"])


def reorder_images(product, ordered_ids):
    """
    Accept a list of ProductImage UUID strings in the desired order and update
    display_order on each.  Raises ValueError if any ID doesn't belong to this
    product.
    """
    existing_ids = set(
        str(pk) for pk in product.images.values_list("pk", flat=True)
    )
    for oid in ordered_ids:
        if str(oid) not in existing_ids:
            raise ValueError(f"Image {oid} does not belong to this product.")

    for order, image_id in enumerate(ordered_ids):
        product.images.filter(pk=image_id).update(display_order=order)


def add_to_listing(image_id, product):
    """
    Mark an image as active on the storefront listing.
    If it is the first listing image, also makes it primary.
    Raises ValueError if the image doesn't belong to the product.
    """
    try:
        img = product.images.get(pk=image_id)
    except ProductImage.DoesNotExist:
        raise ValueError("Image does not belong to this product.")

    if img.is_active_listing:
        return img  # already in listing, nothing to do

    current_listing_count = product.images.filter(is_active_listing=True).count()
    img.is_active_listing = True
    img.listing_order = current_listing_count
    save_fields = ["is_active_listing", "listing_order"]

    if current_listing_count == 0:
        # First listing image — make it primary too.
        product.images.update(is_primary=False)
        img.is_primary = True
        save_fields.append("is_primary")
        product.image = _raw_pid(img.image)
        product.save(update_fields=["image", "updated_at"])

    img.save(update_fields=save_fields)
    return img


def remove_from_listing(image_id, product):
    """
    Remove an image from the storefront listing (keeps it in the Cloudinary gallery).
    If it was primary, promotes the next listing image to primary.
    Raises ValueError if the image doesn't belong to the product.
    """
    try:
        img = product.images.get(pk=image_id)
    except ProductImage.DoesNotExist:
        raise ValueError("Image does not belong to this product.")

    was_primary = img.is_primary
    img.is_active_listing = False
    img.is_primary = False
    img.save(update_fields=["is_active_listing", "is_primary"])

    if was_primary:
        next_img = (
            product.images.filter(is_active_listing=True)
            .order_by("listing_order", "created_at")
            .first()
        )
        if next_img:
            next_img.is_primary = True
            next_img.save(update_fields=["is_primary"])
            product.image = _raw_pid(next_img.image)
        else:
            product.image = None
        product.save(update_fields=["image", "updated_at"])


def reorder_listing_images(product, ordered_ids):
    """
    Accept a list of ProductImage UUID strings in the desired listing order
    and update listing_order on each.
    Raises ValueError if any ID doesn't belong to this product.
    """
    existing_ids = set(
        str(pk) for pk in product.images.values_list("pk", flat=True)
    )
    for oid in ordered_ids:
        if str(oid) not in existing_ids:
            raise ValueError(f"Image {oid} does not belong to this product.")

    for order, image_id in enumerate(ordered_ids):
        product.images.filter(pk=image_id).update(listing_order=order)


def _resolve_cloudinary_folder(product) -> str:
    """
    Return the Cloudinary asset_folder for this product.

    Priority:
      1. product.cloudinary_folder if already stored
      2. Look up product.image via Cloudinary API to find its asset_folder
      3. Derive from category/title as a fallback (for newly created products)
    """
    if product.cloudinary_folder:
        return product.cloudinary_folder

    if product.image:
        try:
            info = cloudinary.api.resource(_raw_pid(product.image))
            folder = info.get("asset_folder", "")
            if folder:
                product.cloudinary_folder = folder
                product.save(update_fields=["cloudinary_folder", "updated_at"])
                return folder
        except Exception:
            pass

    # Fallback: build from category + title (matches upload_product_image convention)
    category_name = product.category.name if product.category else "Uncategorized"
    return f"Assets/{category_name}/{product.title}"


def sync_images_from_cloudinary(product) -> dict:
    """
    Import all images from the product's Cloudinary folder into ProductImage records.

    - Detects the folder automatically from the existing product.image if
      cloudinary_folder is not already set on the product.
    - Skips public_ids that already have a ProductImage record.
    - Marks the image matching product.image as primary; if none match, the
      first imported image becomes primary.
    - Returns {"imported": N, "skipped": N, "folder": "..."}.
    """
    folder = _resolve_cloudinary_folder(product)
    if not folder:
        return {"imported": 0, "skipped": 0, "folder": ""}

    # Fetch all resources in this asset_folder (up to 500).
    try:
        result = cloudinary.api.resources_by_asset_folder(folder, max_results=500)
    except Exception as exc:
        raise RuntimeError(f"Cloudinary API error: {exc}") from exc

    resources = result.get("resources", [])
    if not resources:
        return {"imported": 0, "skipped": 0, "folder": folder}

    # Build set of full public_ids already recorded for this product.
    # Use _raw_pid() so dotted names like 'file.something' are not truncated.
    existing_pids = set(
        _raw_pid(img.image) for img in product.images.all()
    )
    primary_pid = _raw_pid(product.image) if product.image else None

    imported = 0
    skipped = 0

    for order, res in enumerate(resources):
        pid = res["public_id"]

        if pid in existing_pids:
            skipped += 1
            continue

        is_primary = (pid == primary_pid)

        # If no product.image is set, make the first image primary.
        if not primary_pid and order == 0:
            is_primary = True

        listing_count = product.images.filter(is_active_listing=True).count()
        ProductImage.objects.create(
            product=product,
            image=pid,
            is_primary=is_primary,
            display_order=product.images.count(),
            is_active_listing=True,
            listing_order=listing_count,
        )
        existing_pids.add(pid)
        imported += 1

    # If nothing got marked primary, promote the first image.
    if not product.images.filter(is_primary=True).exists():
        first = product.images.order_by("display_order", "created_at").first()
        if first:
            first.is_primary = True
            first.save(update_fields=["is_primary"])
            product.image = _raw_pid(first.image)
            product.save(update_fields=["image", "updated_at"])

    # Keep product.image in sync with the current primary.
    primary_img = product.images.filter(is_primary=True).first()
    if primary_img and _raw_pid(primary_img.image) != _raw_pid(product.image):
        product.image = _raw_pid(primary_img.image)
        product.save(update_fields=["image", "updated_at"])

    return {"imported": imported, "skipped": skipped, "folder": folder}


def sync_variant_images_from_cloudinary(product, variant, folder) -> dict:
    """
    Import all images from a specific Cloudinary folder and assign them to the
    given variant.  Skips public_ids already recorded for this product.
    The first imported image is set as the variant's primary image if none exists.
    Returns {"imported": N, "skipped": N, "folder": "..."}.
    """
    if not folder:
        return {"imported": 0, "skipped": 0, "folder": ""}

    try:
        result = cloudinary.api.resources_by_asset_folder(folder, max_results=500)
    except Exception as exc:
        raise RuntimeError(f"Cloudinary API error: {exc}") from exc

    resources = result.get("resources", [])
    if not resources:
        return {"imported": 0, "skipped": 0, "folder": folder}

    existing_pids = set(
        _raw_pid(img.image) for img in product.images.all()
    )
    variant_has_primary = product.images.filter(variant=variant, is_primary=True).exists()

    imported = 0
    skipped = 0

    for res in resources:
        pid = res["public_id"]

        if pid in existing_pids:
            skipped += 1
            continue

        is_primary = not variant_has_primary
        if is_primary:
            variant_has_primary = True

        listing_count = product.images.filter(is_active_listing=True).count()
        ProductImage.objects.create(
            product=product,
            image=pid,
            variant=variant,
            is_primary=is_primary,
            display_order=product.images.count(),
            is_active_listing=True,
            listing_order=listing_count,
        )
        existing_pids.add(pid)
        imported += 1

    return {"imported": imported, "skipped": skipped, "folder": folder}
