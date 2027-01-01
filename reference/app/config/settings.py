from pathlib import Path

from . import env

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = env.required("DJANGO_SECRET_KEY")
DEBUG = env.boolean("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env.csv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env.csv("DJANGO_CSRF_TRUSTED_ORIGINS")
APP_VERSION = env.text("APP_VERSION", "dev")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "ops",
    "assets",
]

MIDDLEWARE = [
    # 两个 ops 中间件必须在最前：探针不应受 ALLOWED_HOSTS / HTTPS 跳转影响。
    "ops.middleware.RequestIdMiddleware",
    "ops.middleware.HealthCheckMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "ops.middleware.DatabaseUnavailableMiddleware",
]

ROOT_URLCONF = env.text("DJANGO_ROOT_URLCONF", "config.urls")
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

# ---------------------------------------------------------------- 数据库
# 二选一：
#   DB_POOL_MAX_SIZE = 0  每个线程复用自己的长连接，寿命由 DB_CONN_MAX_AGE 控制（默认）。
#                         连接数硬上限 = worker 数 × 线程数。
#   DB_POOL_MAX_SIZE > 0  进程内连接池，连接数硬上限 = worker 数 × 该值。
#                         仅当线程数必须大于可用连接数时才值得用，代价见排障报告 F4。
# Django 不允许两者同时开启，所以用池时 CONN_MAX_AGE 固定为 0。
DB_POOL_MAX_SIZE = env.integer("DB_POOL_MAX_SIZE", 0)
DB_CONN_MAX_AGE = 0 if DB_POOL_MAX_SIZE else env.integer("DB_CONN_MAX_AGE", 60)

_pg_options = " ".join(
    f"-c {name}={env.integer(var, default)}"
    for name, var, default in (
        ("statement_timeout", "DB_STATEMENT_TIMEOUT_MS", 15000),
        ("lock_timeout", "DB_LOCK_TIMEOUT_MS", 3000),
        ("idle_in_transaction_session_timeout", "DB_IDLE_IN_TX_TIMEOUT_MS", 10000),
    )
)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": env.text("DB_HOST", "db"),
        "PORT": env.text("DB_PORT", "5432"),
        "NAME": env.required("DB_NAME"),
        "USER": env.required("DB_USER"),
        "PASSWORD": env.required("DB_PASSWORD"),
        "CONN_MAX_AGE": DB_CONN_MAX_AGE,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "connect_timeout": env.integer("DB_CONNECT_TIMEOUT", 3),
            "application_name": env.text("DB_APPLICATION_NAME", "b5-web"),
            "options": _pg_options,
        },
    }
}
if DB_POOL_MAX_SIZE:
    DATABASES["default"]["OPTIONS"]["pool"] = {
        "min_size": min(env.integer("DB_POOL_MIN_SIZE", 1), DB_POOL_MAX_SIZE),
        "max_size": DB_POOL_MAX_SIZE,
        # 拿不到连接时快速失败（返回 503），不要让线程无限排队。
        "timeout": env.integer("DB_POOL_TIMEOUT", 5),
        "max_idle": 300,
        "max_lifetime": 1800,
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------- 静态 / 媒体
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"  # 构建镜像时生成；发布时复制到 Nginx 的卷
MEDIA_URL = "/media/"
MEDIA_ROOT = env.text("MEDIA_ROOT", "/srv/media")
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"},
}

# ---------------------------------------------------------------- 安全
X_FRAME_OPTIONS = "DENY"
if env.boolean("DJANGO_BEHIND_TLS", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{name}"}
    for name in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]

LANGUAGE_CODE = "zh-hans"
TIME_ZONE = env.text("TZ", "Asia/Shanghai")
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------- 日志
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "config.logs.JsonFormatter"}},
    "handlers": {"stdout": {"class": "logging.StreamHandler", "stream": "ext://sys.stdout", "formatter": "json"}},
    "root": {"handlers": ["stdout"], "level": env.text("LOG_LEVEL", "INFO")},
    "loggers": {
        "django": {"handlers": ["stdout"], "level": "INFO", "propagate": False},
        "psycopg.pool": {"handlers": ["stdout"], "level": "WARNING", "propagate": False},
    },
}

# ---------------------------------------------------------------- 错误聚合（占位）
# 留空即关闭。填入 Sentry 或兼容服务（如 GlitchTip）的 DSN 即生效。
SENTRY_DSN = env.text("SENTRY_DSN")
if SENTRY_DSN:
    import sentry_sdk

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        release=APP_VERSION,
        environment=env.text("SENTRY_ENVIRONMENT", "production"),
        send_default_pii=False,
        traces_sample_rate=0.0,
    )
