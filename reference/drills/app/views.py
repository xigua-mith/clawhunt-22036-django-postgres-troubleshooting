"""故障演练接口。只通过 drills/compose.drill.yaml 挂载，不在生产镜像里。"""
import hashlib
import os
import signal
import time

from django.db import connection, transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from assets.models import Department

ROW = {"code": "DRILL", "defaults": {"name": "演练"}}


def _seconds(request):
    return min(float(request.GET.get("s", "1")), 60)


def sleep(request):
    """模拟慢的外部调用，不碰数据库。"""
    time.sleep(_seconds(request))
    return JsonResponse({"ok": True})


def cpu(request):
    """模拟耗时的 C 扩展调用（图片、加密、压缩等）。期间 Python 信号处理函数无法执行。"""
    started = time.perf_counter()
    hashlib.pbkdf2_hmac("sha256", b"x", b"y", 200_000)
    rate = 200_000 / (time.perf_counter() - started)
    hashlib.pbkdf2_hmac("sha256", b"x", b"y", int(rate * _seconds(request)))
    return JsonResponse({"ok": True})


def crash(request):
    """模拟 worker 被内核 OOM killer 杀死。"""
    os.kill(os.getpid(), signal.SIGKILL)


def slow_sql(request):
    """模拟慢查询。"""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_sleep(%s)", [_seconds(request)])
    return JsonResponse({"ok": True})


@transaction.atomic
def hold_tx(request):
    """反面写法：持有行锁时去做慢的外部调用。"""
    Department.objects.get_or_create(**ROW)
    Department.objects.select_for_update().get(code="DRILL")
    time.sleep(_seconds(request))
    return JsonResponse({"ok": True})


def touch(request):
    """更新同一行，会被 hold_tx 阻塞。"""
    updated = Department.objects.filter(code="DRILL").update(name="演练")
    return JsonResponse({"updated": updated})


@csrf_exempt
def echo(request):
    return JsonResponse({"ok": True})
