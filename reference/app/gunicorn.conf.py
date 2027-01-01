"""Gunicorn 配置。超时链路必须由内到外递增：
语句 15s，worker 失去心跳 30s，代理上游读空闲 35s。gthread 不会逐个中止慢请求。
"""
import os


def _int(name, default):
    return int(os.environ.get(name) or default)


bind = "0.0.0.0:8000"
worker_class = os.environ.get("GUNICORN_WORKER_CLASS") or "gthread"
workers = _int("GUNICORN_WORKERS", 3)
threads = _int("GUNICORN_THREADS", 4)
timeout = _int("GUNICORN_TIMEOUT", 30)
graceful_timeout = _int("GUNICORN_GRACEFUL_TIMEOUT", 30)
# 开启上游连接复用时应比代理的上游空闲期限长。
keepalive = _int("GUNICORN_KEEPALIVE", 75)

worker_tmp_dir = "/dev/shm"  # 心跳文件放内存，避免磁盘抖动造成误杀
control_socket_disable = True  # 容器根文件系统只读，不需要控制套接字
# 只有容器网络内的 Nginx 能访问 8000 端口（未映射到宿主机）。
forwarded_allow_ips = "*"

accesslog = "-"
access_log_format = (
    '{"ts":"%(t)s","logger":"gunicorn.access","request_id":"%({x-request-id}i)s",'
    '"method":"%(m)s","path":"%(U)s","status":%(s)s,"duration_us":%(D)s,"pid":"%(p)s"}'
)
logconfig_dict = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {"()": "config.logs.JsonFormatter"},
        "raw": {"format": "%(message)s"},
    },
    "handlers": {
        "error": {"class": "logging.StreamHandler", "stream": "ext://sys.stderr", "formatter": "json"},
        "access": {"class": "logging.StreamHandler", "stream": "ext://sys.stdout", "formatter": "raw"},
    },
    "root": {"handlers": ["error"], "level": "INFO"},
    "loggers": {
        "gunicorn.error": {"handlers": ["error"], "level": "INFO", "propagate": False},
        "gunicorn.access": {"handlers": ["access"], "level": "INFO", "propagate": False},
    },
}
