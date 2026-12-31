"""Idempotently seed demo inventory data."""

from django.core.management.base import BaseCommand

from inventory.models import Category, Product

CATEGORIES = [
    ("Hardware", "hardware"),
    ("Stationery", "stationery"),
]

PRODUCTS = [
    # sku, name, category slug, price_cents, stock
    ("HW-001", "Cordless Drill", "hardware", 8999, 14),
    ("HW-002", "Hex Key Set", "hardware", 1299, 120),
    ("ST-001", "Notebook A5", "stationery", 499, 300),
    ("ST-002", "Ballpoint Pen (10-pack)", "stationery", 899, 85),
]


class Command(BaseCommand):
    help = "Seed demo categories and products (safe to run repeatedly)."

    def handle(self, *args, **options):
        categories = {}
        for name, slug in CATEGORIES:
            category, _ = Category.objects.get_or_create(
                slug=slug, defaults={"name": name}
            )
            categories[slug] = category
        for sku, name, slug, price_cents, stock in PRODUCTS:
            Product.objects.update_or_create(
                sku=sku,
                defaults={
                    "name": name,
                    "category": categories[slug],
                    "price_cents": price_cents,
                    "stock": stock,
                },
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {Category.objects.count()} categories, "
                f"{Product.objects.count()} products."
            )
        )
