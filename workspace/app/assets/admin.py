from django.contrib import admin

from .models import Asset, Department


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("code", "name")
    search_fields = ("code", "name")


@admin.register(Asset)
class AssetAdmin(admin.ModelAdmin):
    list_display = ("tag", "name", "department", "status", "created_at")
    list_filter = ("status", "department")
    list_select_related = ("department",)
    search_fields = ("tag", "name")
