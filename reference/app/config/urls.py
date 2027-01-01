from django.contrib import admin
from django.urls import path

from assets import views

urlpatterns = [
    path("", views.home, name="home"),
    path("api/assets/", views.asset_list, name="asset-list"),
    path("api/assets/<int:pk>/", views.asset_detail, name="asset-detail"),
    path("api/stats/", views.stats, name="stats"),
    path("media/<path:path>", views.protected_media, name="media"),
    path("admin/", admin.site.urls),
]
