from django.db import connection
from django.http import JsonResponse
from django.urls import path
from config.urls import urlpatterns as app_urls


def busy(request):
    # 限定时长，限于隔离现场的压测端点。
    with connection.cursor() as cur:
        cur.execute("SELECT pg_sleep(0.6)")
    return JsonResponse({"ok": True})


urlpatterns = app_urls + [path("_incident/read", busy)]

