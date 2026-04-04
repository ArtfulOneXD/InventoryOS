from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from catalog.models import Category, Product, ProductStatus, Supplier
from inventory.models import InventoryItem


CATEGORIES = [
    {
        "name": "Earrings",
        "description": "Handmade earrings including beadwork, polymer clay, floral, and geometric designs.",
    },
    {
        "name": "Bracelets",
        "description": "Handmade bracelets featuring beadwork, folk-inspired color palettes, and giftable artisan styles.",
    },
    {
        "name": "Chokers",
        "description": "Statement chokers with bead embroidery, layered textures, and artisan detailing.",
    },
    {
        "name": "Necklaces",
        "description": "Necklaces inspired by beadwork traditions, folk-art motifs, and elegant handmade styling.",
    },
    {
        "name": "Ties and Scarves",
        "description": "Decorative artisan accessories styled for folk-inspired and occasion wear looks.",
    },
    {
        "name": "Sets",
        "description": "Matching jewelry sets curated as coordinated handmade pieces.",
    },
    {
        "name": "Exclusive Pieces",
        "description": "Small-batch or one-of-a-kind artisan pieces with premium detailing.",
    },
]


SUPPLIERS = [
    {
        "name": "Lviv Bead Atelier",
        "email": "hello@lvivbeadatelier.example",
        "phone": "+380-50-100-2001",
        "website": "https://lvivbeadatelier.example",
        "notes": "Small artisan workshop focused on Ukrainian-inspired beadwork and statement necklaces.",
    },
    {
        "name": "Poltava Clay Studio",
        "email": "studio@poltavaclay.example",
        "phone": "+380-50-100-2002",
        "website": "https://poltavaclay.example",
        "notes": "Independent maker creating lightweight polymer clay earrings in floral and geometric styles.",
    },
    {
        "name": "Bukovyna Folk Crafts",
        "email": "info@bukovynafolk.example",
        "phone": "+380-50-100-2003",
        "website": "https://bukovynafolk.example",
        "notes": "Local artisan source for folk-art-inspired jewelry and ceremonial beadwork pieces.",
    },
    {
        "name": "Kyiv Handmade Collective",
        "email": "makers@kyivcollective.example",
        "phone": "+380-50-100-2004",
        "website": "https://kyivcollective.example",
        "notes": "Maker collective offering small-batch accessories, sets, and boutique exclusives.",
    },
]


PRODUCTS = [
    {
        "title": "Sky Blue Beaded Drop Earrings",
        "sku": "LT-EAR-001",
        "price": Decimal("24.00"),
        "cost": Decimal("8.50"),
        "category": "Earrings",
        "supplier": "Lviv Bead Atelier",
        "barcode": "LT-EAR-001",
        "materials": "Czech seed beads, stainless steel hooks",
        "size_details": "Approx. 6 cm drop",
        "description": "Handmade beadwork earrings in soft sky blue tones with a lightweight feel and flowing drop silhouette.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 4,
        "low_stock_threshold": 2,
    },
    {
        "title": "Wildflower Polymer Clay Stud Earrings",
        "sku": "LT-EAR-002",
        "price": Decimal("18.00"),
        "cost": Decimal("6.00"),
        "category": "Earrings",
        "supplier": "Poltava Clay Studio",
        "barcode": "",
        "materials": "Polymer clay, stainless steel posts",
        "size_details": "Approx. 1.8 cm width",
        "description": "Lightweight polymer clay earrings with a hand-sculpted floral pattern in cream, blush, and meadow green.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 6,
        "low_stock_threshold": 2,
    },
    {
        "title": "Poppy Meadow Floral Dangle Earrings",
        "sku": "LT-EAR-003",
        "price": Decimal("26.00"),
        "cost": Decimal("9.75"),
        "category": "Earrings",
        "supplier": "Poltava Clay Studio",
        "barcode": "",
        "materials": "Polymer clay, brass findings",
        "size_details": "Approx. 5 cm drop",
        "description": "Floral handmade earrings inspired by poppy fields, designed to feel airy, colorful, and easy to wear all day.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 3,
        "low_stock_threshold": 2,
    },
    {
        "title": "Midnight Geometry Statement Earrings",
        "sku": "LT-EAR-004",
        "price": Decimal("29.00"),
        "cost": Decimal("10.50"),
        "category": "Earrings",
        "supplier": "Poltava Clay Studio",
        "barcode": "LT-EAR-004",
        "materials": "Polymer clay, matte black accents, surgical steel posts",
        "size_details": "Approx. 6.5 cm drop",
        "description": "Modern geometric earrings in black, ivory, and gold tones with a lightweight statement look.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 5,
        "low_stock_threshold": 2,
    },
    {
        "title": "Berry Bloom Beaded Choker",
        "sku": "LT-CHO-001",
        "price": Decimal("42.00"),
        "cost": Decimal("16.00"),
        "category": "Chokers",
        "supplier": "Lviv Bead Atelier",
        "barcode": "",
        "materials": "Glass seed beads, clasp closure",
        "size_details": "Approx. 35 cm with extender",
        "description": "Handwoven beadwork choker in berry, rose, and cream tones with floral rhythm and a soft, lightweight drape.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 2,
        "low_stock_threshold": 1,
    },
    {
        "title": "Sunlit Marigold Collar Choker",
        "sku": "LT-CHO-002",
        "price": Decimal("48.00"),
        "cost": Decimal("18.00"),
        "category": "Chokers",
        "supplier": "Bukovyna Folk Crafts",
        "barcode": "",
        "materials": "Czech beads, woven thread base",
        "size_details": "Approx. 34 cm collar fit",
        "description": "Folk-art-inspired handmade choker featuring marigold yellow beadwork and warm geometric patterning.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 2,
        "low_stock_threshold": 1,
    },
    {
        "title": "Blue Wheat Ukrainian Beadwork Necklace",
        "sku": "LT-NEC-001",
        "price": Decimal("58.00"),
        "cost": Decimal("22.00"),
        "category": "Necklaces",
        "supplier": "Lviv Bead Atelier",
        "barcode": "LT-NEC-001",
        "materials": "Seed beads, woven beaded panel, clasp",
        "size_details": "Approx. 46 cm length",
        "description": "A Ukrainian-inspired beadwork necklace in deep blue, gold, and wheat tones with elegant handcrafted texture.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 3,
        "low_stock_threshold": 1,
    },
    {
        "title": "Red Poppy Gerdan Necklace",
        "sku": "LT-NEC-002",
        "price": Decimal("74.00"),
        "cost": Decimal("29.00"),
        "category": "Necklaces",
        "supplier": "Bukovyna Folk Crafts",
        "barcode": "",
        "materials": "Glass seed beads, traditional woven beadwork",
        "size_details": "Approx. 50 cm with long drape",
        "description": "Traditional gerdan-style necklace with red poppy motifs, black contrast lines, and strong folk-art-inspired geometry.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 2,
        "low_stock_threshold": 1,
    },
    {
        "title": "Forest Vine Gerdan Necklace",
        "sku": "LT-NEC-003",
        "price": Decimal("76.00"),
        "cost": Decimal("30.00"),
        "category": "Necklaces",
        "supplier": "Bukovyna Folk Crafts",
        "barcode": "",
        "materials": "Seed beads, woven panel beadwork",
        "size_details": "Approx. 52 cm length",
        "description": "A handmade beadwork gerdan in forest green, ivory, and black with vine-inspired folk patterning.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 2,
        "low_stock_threshold": 1,
    },
    {
        "title": "Pearl Mist Layered Necklace",
        "sku": "LT-NEC-004",
        "price": Decimal("44.00"),
        "cost": Decimal("15.50"),
        "category": "Necklaces",
        "supplier": "Kyiv Handmade Collective",
        "barcode": "",
        "materials": "Glass pearls, crystal accents, gold-tone chain",
        "size_details": "Approx. 42 cm layered fit",
        "description": "A delicate handmade necklace with pearl-inspired beading, soft shimmer, and a lightweight layered silhouette.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 4,
        "low_stock_threshold": 2,
    },
    {
        "title": "Sunflower Folk Bracelet",
        "sku": "LT-BRA-001",
        "price": Decimal("22.00"),
        "cost": Decimal("7.50"),
        "category": "Bracelets",
        "supplier": "Kyiv Handmade Collective",
        "barcode": "",
        "materials": "Seed beads, elastic cord",
        "size_details": "Approx. 17 cm stretch fit",
        "description": "A cheerful handmade bracelet with sunflower-inspired beadwork in yellow, blue, and black accent tones.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 6,
        "low_stock_threshold": 2,
    },
    {
        "title": "Ivory Bloom Bracelet",
        "sku": "LT-BRA-002",
        "price": Decimal("24.00"),
        "cost": Decimal("8.25"),
        "category": "Bracelets",
        "supplier": "Kyiv Handmade Collective",
        "barcode": "LT-BRA-002",
        "materials": "Glass beads, floral spacer details, clasp",
        "size_details": "Approx. 18 cm length",
        "description": "Elegant floral bracelet with ivory and blush beadwork, soft shimmer, and a refined lightweight finish.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 5,
        "low_stock_threshold": 2,
    },
    {
        "title": "Blue Meadow Necklace and Bracelet Set",
        "sku": "LT-SET-001",
        "price": Decimal("68.00"),
        "cost": Decimal("24.00"),
        "category": "Sets",
        "supplier": "Lviv Bead Atelier",
        "barcode": "",
        "materials": "Seed beads, matching beadwork set, metal clasps",
        "size_details": "Necklace approx. 44 cm, bracelet approx. 18 cm",
        "description": "Matching handmade set featuring coordinated blue meadow beadwork with a lightweight necklace and bracelet pairing.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 2,
        "low_stock_threshold": 1,
    },
    {
        "title": "Poppy Ribbon Jewelry Set",
        "sku": "LT-SET-002",
        "price": Decimal("72.00"),
        "cost": Decimal("26.50"),
        "category": "Sets",
        "supplier": "Bukovyna Folk Crafts",
        "barcode": "",
        "materials": "Bead embroidery, glass beads, ribbon backing",
        "size_details": "Necklace approx. 40 cm, bracelet approx. 17 cm",
        "description": "A coordinated floral jewelry set with red poppy tones, bead embroidery, and folk-art-inspired detailing.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 1,
        "low_stock_threshold": 1,
    },
    {
        "title": "Midnight Velvet Exclusive Choker",
        "sku": "LT-EXC-001",
        "price": Decimal("95.00"),
        "cost": Decimal("35.00"),
        "category": "Exclusive Pieces",
        "supplier": "Kyiv Handmade Collective",
        "barcode": "",
        "materials": "Velvet band, crystal beadwork, hand-finished clasp",
        "size_details": "Approx. 33 cm with extender",
        "description": "A premium exclusive choker with midnight-toned beadwork, rich texture, and a dramatic lightweight evening look.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": True,
        "quantity_available": 1,
        "low_stock_threshold": 1,
    },
    {
        "title": "Golden Wheat Exclusive Necklace",
        "sku": "LT-EXC-002",
        "price": Decimal("110.00"),
        "cost": Decimal("42.00"),
        "category": "Exclusive Pieces",
        "supplier": "Lviv Bead Atelier",
        "barcode": "",
        "materials": "Fine Czech beads, crystal accents, woven centerpiece",
        "size_details": "Approx. 48 cm statement length",
        "description": "One-of-a-kind necklace inspired by golden wheat fields, combining refined beadwork and Ukrainian-inspired artisan design.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": True,
        "quantity_available": 1,
        "low_stock_threshold": 1,
    },
    {
        "title": "Embroidered Folk Scarf Tie Accent",
        "sku": "LT-ACC-001",
        "price": Decimal("27.00"),
        "cost": Decimal("9.00"),
        "category": "Ties and Scarves",
        "supplier": "Kyiv Handmade Collective",
        "barcode": "",
        "materials": "Soft scarf tie, beaded accent, embroidered detail",
        "size_details": "Approx. 90 cm scarf tie length",
        "description": "Handmade scarf tie accessory with folk-inspired beadwork accents, floral embroidery, and soft lightweight drape.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 3,
        "low_stock_threshold": 1,
    },
    {
        "title": "Rose Garden Beaded Necklace",
        "sku": "LT-NEC-005",
        "price": Decimal("54.00"),
        "cost": Decimal("20.00"),
        "category": "Necklaces",
        "supplier": "Lviv Bead Atelier",
        "barcode": "",
        "materials": "Glass seed beads, floral beadwork pattern",
        "size_details": "Approx. 45 cm length",
        "description": "Soft rose and green beadwork necklace with floral patterning, artisanal finish, and comfortable lightweight wear.",
        "status": ProductStatus.ACTIVE,
        "is_one_of_a_kind": False,
        "quantity_available": 4,
        "low_stock_threshold": 2,
    },
]


class Command(BaseCommand):
    help = "Seed realistic handmade jewelry demo inventory for InventoryOS."

    @transaction.atomic
    def handle(self, *args, **options):
        categories = {}
        suppliers = {}
        products_created = 0
        products_updated = 0

        for category_data in CATEGORIES:
            category, _ = Category.objects.update_or_create(
                slug=slugify(category_data["name"]),
                defaults=category_data,
            )
            categories[category.name] = category

        for supplier_data in SUPPLIERS:
            supplier, _ = Supplier.objects.update_or_create(
                name=supplier_data["name"],
                defaults=supplier_data,
            )
            suppliers[supplier.name] = supplier

        for product_data in PRODUCTS:
            product_defaults = {
                "title": product_data["title"],
                "slug": slugify(product_data["title"]),
                "price": product_data["price"],
                "cost": product_data["cost"],
                "category": categories[product_data["category"]],
                "supplier": suppliers.get(product_data["supplier"]) if product_data.get("supplier") else None,
                "barcode": product_data["barcode"],
                "materials": product_data["materials"],
                "size_details": product_data["size_details"],
                "description": product_data["description"],
                "status": product_data["status"],
                "is_one_of_a_kind": product_data.get("is_one_of_a_kind", False),
            }

            product, created = Product.objects.update_or_create(
                sku=product_data["sku"],
                defaults=product_defaults,
            )

            InventoryItem.objects.update_or_create(
                product=product,
                defaults={
                    "quantity_available": product_data["quantity_available"],
                    "low_stock_threshold": product_data["low_stock_threshold"],
                },
            )

            if created:
                products_created += 1
            else:
                products_updated += 1

        self.stdout.write(self.style.SUCCESS("Jewelry demo inventory seeded successfully."))
        self.stdout.write(f"Categories: {len(categories)}")
        self.stdout.write(f"Sources: {len(suppliers)}")
        self.stdout.write(f"Products created: {products_created}")
        self.stdout.write(f"Products updated: {products_updated}")
