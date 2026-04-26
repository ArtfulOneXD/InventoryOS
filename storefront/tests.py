from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from catalog.models import Product, ProductStatus, ProductVariant
from storefront.models import PersistentCartItem


class ShopFilterFallbackTests(TestCase):
    def _create_product_with_option(self, *, title: str, slug: str, sku: str, option_name: str, option_label: str):
        product = Product.objects.create(
            title=title,
            slug=slug,
            sku=sku,
            price=Decimal("30.00"),
            status=ProductStatus.ACTIVE,
            option_name=option_name,
        )
        ProductVariant.objects.create(
            product=product,
            sku=f"{sku}-ALT",
            price=Decimal("30.00"),
            option_label=option_label,
            option_type="",
            is_active=True,
        )
        return product

    def test_shop_color_filter_uses_product_option_name_when_variant_type_is_blank(self):
        blue_product = self._create_product_with_option(
            title="Blue Bracelet",
            slug="blue-bracelet",
            sku="SHOP-COLOR-001",
            option_name="Color",
            option_label="Blue",
        )
        self._create_product_with_option(
            title="Red Bracelet",
            slug="red-bracelet",
            sku="SHOP-COLOR-002",
            option_name="Color",
            option_label="Red",
        )

        response = self.client.get(reverse("storefront:shop"), {"color": "Blue"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([product.slug for product in response.context["products"]], [blue_product.slug])
        self.assertIn("Blue", response.context["colors"])
        self.assertIn("Red", response.context["colors"])

    def test_shop_size_filter_uses_product_option_name_when_variant_type_is_blank(self):
        large_product = self._create_product_with_option(
            title="Large Necklace",
            slug="large-necklace",
            sku="SHOP-SIZE-001",
            option_name="Size",
            option_label="Large",
        )
        self._create_product_with_option(
            title="Small Necklace",
            slug="small-necklace",
            sku="SHOP-SIZE-002",
            option_name="Size",
            option_label="Small",
        )

        response = self.client.get(reverse("storefront:shop"), {"size": "Large"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([product.slug for product in response.context["products"]], [large_product.slug])
        self.assertIn("Large", response.context["sizes"])
        self.assertIn("Small", response.context["sizes"])

    def test_shop_supports_price_sorting(self):
        low = Product.objects.create(
            title="Budget Earrings",
            slug="budget-earrings",
            sku="SHOP-SORT-001",
            price=Decimal("20.00"),
            status=ProductStatus.ACTIVE,
        )
        high = Product.objects.create(
            title="Statement Necklace",
            slug="statement-necklace",
            sku="SHOP-SORT-002",
            price=Decimal("120.00"),
            status=ProductStatus.ACTIVE,
        )

        response = self.client.get(reverse("storefront:shop"), {"sort": "price_high"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([product.slug for product in response.context["products"]], [high.slug, low.slug])

    def test_shop_paginates_large_catalog(self):
        for index in range(30):
            Product.objects.create(
                title=f"Catalog Item {index:02d}",
                slug=f"catalog-item-{index:02d}",
                sku=f"SHOP-PAGE-{index:03d}",
                price=Decimal("30.00"),
                status=ProductStatus.ACTIVE,
            )

        response = self.client.get(reverse("storefront:shop"), {"page": 2})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].number, 2)
        self.assertEqual(response.context["paginator"].count, 30)
        self.assertEqual(len(response.context["products"]), 6)


class PersistentCartTests(TestCase):
    def test_authenticated_cart_view_merges_session_cart_into_database(self):
        user = get_user_model().objects.create_user(
            username="cart-user@example.com",
            email="cart-user@example.com",
            password="test-pass-123",
        )
        product = Product.objects.create(
            title="Persistent Cart Necklace",
            slug="persistent-cart-necklace",
            sku="PERSIST-001",
            price=Decimal("40.00"),
            status=ProductStatus.ACTIVE,
        )
        variant = ProductVariant.objects.get(product=product, is_default=True)
        variant.inventory_item.quantity_available = 3
        variant.inventory_item.save(update_fields=["quantity_available"])

        session = self.client.session
        session["cart"] = {
            str(variant.pk): {
                "qty": 2,
                "price": str(variant.price),
                "title": product.title,
                "product_id": str(product.pk),
                "variant_id": str(variant.pk),
                "option_label": "",
            }
        }
        session.save()

        self.client.force_login(user)
        response = self.client.get(reverse("storefront:cart"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(PersistentCartItem.objects.get(user=user, variant=variant).quantity, 2)
        self.assertEqual(self.client.session.get("cart"), {})
