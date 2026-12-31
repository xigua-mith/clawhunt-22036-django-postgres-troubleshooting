import time

from django.db import connection
from django.http import JsonResponse

from .models import Product


def home(request):
    """Homepage: proves the full proxy -> gunicorn -> Django chain."""
    return JsonResponse(
        {
            "service": "inventory",
            "status": "ok",
            "endpoints": ["/healthz/", "/api/products/"],
        }
    )


def healthz(request):
    """Liveness + database connectivity check with latency.

    Returns 503 (not a hang) when the database is unreachable, so load
    balancers / compose healthchecks can act on it. The connect timeout
    in settings bounds how long this can block.
    """
    start = time.monotonic()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception as exc:
        return JsonResponse(
            {"status": "error", "database": "unreachable",
             "detail": str(exc)},
            status=503,
        )
    return JsonResponse(
        {
            "status": "ok",
            "database": "ok",
            "db_latency_ms": round((time.monotonic() - start) * 1000, 2),
        }
    )


def product_list(request):
    products = Product.objects.select_related("category").all()
    data = [
        {
            "sku": p.sku,
            "name": p.name,
            "category": p.category.slug,
            "price_cents": p.price_cents,
            "stock": p.stock,
        }
        for p in products
    ]
    return JsonResponse({"count": len(data), "products": data})
