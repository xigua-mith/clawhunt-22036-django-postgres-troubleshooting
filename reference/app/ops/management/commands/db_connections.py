"""连接水位检查，供 cron / 监控系统调用。

退出码：0 正常，1 告警，2 严重（含连不上数据库）。
"""
import json

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import OperationalError, connection

from config import env

QUERY = """
SELECT
  current_setting('max_connections')::int
    - current_setting('superuser_reserved_connections')::int            AS usable,
  count(*)                                                              AS used,
  count(*) FILTER (WHERE state = 'active')                              AS active,
  count(*) FILTER (WHERE state = 'idle')                                AS idle,
  count(*) FILTER (WHERE state LIKE 'idle in transaction%%')            AS idle_in_tx,
  count(*) FILTER (WHERE wait_event_type = 'Lock')                      AS waiting_lock,
  coalesce(round(extract(epoch FROM max(now() - xact_start)
    FILTER (WHERE pid <> pg_backend_pid())))::int, 0)                   AS longest_tx_s
FROM pg_stat_activity
WHERE backend_type = 'client backend'
"""


class Command(BaseCommand):
    help = "检查数据库连接水位、长事务与锁等待"
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--warn", type=int, default=70, help="连接使用率告警阈值 %%")
        parser.add_argument("--crit", type=int, default=85, help="连接使用率严重阈值 %%")
        parser.add_argument("--max-tx", type=int, default=30, help="最长事务告警阈值（秒）")

    def handle(self, *args, **options):
        per_worker = settings.DB_POOL_MAX_SIZE or env.integer("GUNICORN_THREADS", 4)
        # 监控只需要一个直连，不经过连接池：连不上时立刻得到数据库给出的真实原因。
        connection.settings_dict["OPTIONS"].pop("pool", None)
        try:
            with connection.cursor() as cursor:
                cursor.execute(QUERY, [])
                names = [column.name for column in cursor.description]
                data = dict(zip(names, cursor.fetchone()))
        except OperationalError as exc:
            self.stdout.write(json.dumps({"level": "CRIT", "error": str(exc).strip()}, ensure_ascii=False))
            raise SystemExit(2)

        data["used_pct"] = round(100 * data["used"] / data["usable"], 1)
        data["web_peak_per_replica"] = env.integer("GUNICORN_WORKERS", 3) * per_worker

        reasons = []
        level = 0
        if data["used_pct"] >= options["crit"]:
            level, reasons = 2, [f"连接使用率 {data['used_pct']}% >= {options['crit']}%"]
        elif data["used_pct"] >= options["warn"]:
            level, reasons = 1, [f"连接使用率 {data['used_pct']}% >= {options['warn']}%"]
        if data["longest_tx_s"] >= options["max_tx"]:
            level = max(level, 1)
            reasons.append(f"最长事务 {data['longest_tx_s']}s >= {options['max_tx']}s")
        if data["web_peak_per_replica"] > data["usable"]:
            level = max(level, 1)
            reasons.append("单副本理论峰值连接数超过数据库可用上限，配置超卖")

        data = {"level": ("OK", "WARN", "CRIT")[level], "reasons": reasons, **data}
        self.stdout.write(json.dumps(data, ensure_ascii=False))
        raise SystemExit(level)
