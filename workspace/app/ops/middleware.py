import logging
import re
import time
import uuid

from django.conf import settings
from django.db import OperationalError, connection
from django.http import JsonResponse

from config.logs import request_id_var

logger = logging.getLogger("ops")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class RequestIdMiddleware:
    """沿用 Nginx 生成的 X-Request-ID，使三层日志可以用同一个 ID 串起来。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get("X-Request-ID", "")
        request_id = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        try:
            response = self.get_response(request)
            response["X-Request-ID"] = request_id
            return response
        finally:
            request_id_var.reset(token)


class HealthCheckMiddleware:
    """/livez 只看进程；/healthz 额外检查数据库，失败返回 503。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/livez":
            return JsonResponse({"status": "ok", "version": settings.APP_VERSION})
        if request.path == "/healthz":
            return JsonResponse({"status": "ok", "db": "ok", "version": settings.APP_VERSION})
        return self.get_response(request)

    @staticmethod
    def _ready():
        started = time.monotonic()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception as exc:  # 探针必须给出结论，不能抛 500
            logger.error("healthz 数据库检查失败: %s", exc, extra={"event": "healthz_db_failed"})
            body = {"status": "error", "db": "unavailable", "version": settings.APP_VERSION}
            return JsonResponse(body, status=503)
        elapsed = round((time.monotonic() - started) * 1000, 1)
        return JsonResponse({"status": "ok", "db": "ok", "db_ms": elapsed, "version": settings.APP_VERSION})


class DatabaseUnavailableMiddleware:
    """数据库连不上、取连接超时、语句或锁超时：返回 503，而不是笼统的 500。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        # 事务空闲超时会抛 InternalError，那是代码缺陷，保留 500 并上报。
        if not isinstance(exception, OperationalError):
            return None
        logger.error(
            "数据库不可用: %s",
            str(exception).strip().splitlines()[0] if str(exception).strip() else type(exception).__name__,
            exc_info=exception,
            extra={"event": "db_unavailable", "path": request.path, "method": request.method, "status_code": 503},
        )
        response = JsonResponse({"error": "database_unavailable", "request_id": request_id_var.get()}, status=503)
        response["Retry-After"] = "5"
        return response
