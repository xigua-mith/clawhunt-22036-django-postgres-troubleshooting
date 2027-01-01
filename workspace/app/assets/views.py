from pathlib import PurePosixPath
from urllib.parse import quote

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET

from .models import Asset

PAGE_SIZE = 50


def _to_dict(asset: Asset) -> dict:
    return {
        "id": asset.id,
        "tag": asset.tag,
        "name": asset.name,
        "department": asset.department.name,
        "status": asset.status,
        "location": asset.location,
        "serial_number": asset.serial_number,
        "remark": asset.remark,
    }


@require_GET
def home(request):
    context = {
        "assets": Asset.objects.select_related("department")[:10],
        "total": Asset.objects.count(),
        "version": settings.APP_VERSION,
    }
    return render(request, "assets/home.html", context)


@require_GET
def asset_list(request):
    queryset = Asset.objects.select_related("department")
    status = request.GET.get("status")
    if status:
        queryset = queryset.filter(status=status)
    return JsonResponse({"results": [_to_dict(asset) for asset in queryset[:PAGE_SIZE]]})


@require_GET
def asset_detail(request, pk):
    return JsonResponse(_to_dict(get_object_or_404(Asset.objects.select_related("department"), pk=pk)))


@require_GET
def stats(request):
    rows = Asset.objects.filter(status=Asset.Status.IN_USE).order_by().values("status").annotate(count=Count("id"))
    return JsonResponse({row["status"]: row["count"] for row in rows})


@require_GET
@staff_member_required
def protected_media(request, path):
    """附件要先鉴权：Django 判断权限，文件内容由 Nginx 通过 X-Accel-Redirect 发送。"""
    clean = PurePosixPath(path)
    if clean.is_absolute() or ".." in clean.parts:
        raise Http404
    response = HttpResponse()
    response["X-Accel-Redirect"] = "/protected-media/" + quote(str(clean))
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(clean.name)}"
    del response["Content-Type"]  # 交给 Nginx 按扩展名判断
    return response
