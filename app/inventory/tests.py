from django.test import TestCase
from django.urls import reverse

from .models import Category, Product


class ProductListTests(TestCase):
    def test_product_list_returns_database_rows(self):
        category = Category.objects.create(name="Hardware", slug="hardware")
        Product.objects.create(
            sku="HW-999", name="Test Widget", category=category,
            price_cents=100, stock=1,
        )
        response = self.client.get(reverse("product-list"))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["products"][0]["sku"], "HW-999")
