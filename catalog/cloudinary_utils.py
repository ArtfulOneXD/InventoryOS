import cloudinary.uploader


def upload_product_image(file, category_name: str, product_title: str) -> str:
    """
    Upload a product image to Cloudinary under Assets/{category}/{product}/.

    Matches the existing OneDrive folder structure:
        Assets/Bracelets/Green Dragon Bracelet/filename
        Assets/Earrings/Peacock eye earrings/filename
        Assets/Necklaces/Eye Necklace/filename

    Returns the Cloudinary public_id to assign to product.image.
    Called by the product create/edit views in the dashboard.
    """
    folder = f"Assets/{category_name}/{product_title}"
    result = cloudinary.uploader.upload(
        file,
        folder=folder,
        use_filename=True,
        unique_filename=True,
        overwrite=False,
    )
    return result["public_id"]
