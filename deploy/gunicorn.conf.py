"""Gunicorn process configuration.

Sizing rationale (REPORT.md section 1):
* workers = 2 x CPU + 1 is the classic starting point; here it is
  env-tunable (WEB_CONCURRENCY) and defaults to 3 for a small
  internal system. Each worker x thread holds at most one persistent
  DB connection, so 3 workers x 2 threads = 6 connections worst case.
* gthread workers suit this IO-bound CRUD workload: threads absorb
  DB wait time without multiplying processes/connections.
* timeout 60s sits above the 30s DB statement_timeout (Django fails
  first with a logged 500) and below Nginx proxy_read_timeout 75s.
* max_requests recycles workers to bound memory creep; jitter avoids
  all workers recycling at the same moment (thundering herd -> 502s).
"""

import os

bind = "0.0.0.0:8000"
workers = int(os.environ.get("WEB_CONCURRENCY", "3"))
threads = int(os.environ.get("WEB_THREADS", "2"))
worker_class = "gthread"
timeout = int(os.environ.get("WEB_TIMEOUT", "60"))
graceful_timeout = 30
keepalive = 5
max_requests = 1000
max_requests_jitter = 100
preload_app = True

# Logs to stdout/stderr; Django app logs are JSON (settings.LOGGING).
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info").lower()
