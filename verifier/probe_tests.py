#!/usr/bin/env python3
"""Reproduce false positives of the original smoke and load scripts against a local HTTP fixture."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread

REF = Path(__file__).resolve().parents[1] / "reference"


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        asset = {"id": 1, "status": "retired"}
        ready = {"status": "ok", "db": "ok", "version": "sample"}
        if self.server.bad == "health":
            ready.update(status="error", db="unavailable")
        if self.server.bad == "version":
            ready["version"] = "stale"
        content = {
            "/livez": {"status": "ok"}, "/healthz": ready,
            "/": '<link href="/static/assets/site.ab1c.css">',
            "/static/assets/site.ab1c.css": "body{}",
            "/api/assets/": {"results": [asset]}, "/api/assets/1/": asset,
            "/api/stats/": {} if self.server.bad == "stats" else {"retired": 1},
            "/admin/login/": "<input name='csrfmiddlewaretoken'>"
        }
        self.send_response(502 if self.path == "/failure" else 200 if self.path in content else 404)
        self.send_header("X-Request-ID", "localTestId")
        self.end_headers()
        value = content.get(self.path, "")
        self.wfile.write((value if isinstance(value, str) else json.dumps(value)).encode())

    def log_message(self, *args):
        pass


with tempfile.TemporaryDirectory(prefix="b5-probes-") as tmp, HTTPServer(("127.0.0.1", 0), Fixture) as srv:
    root = Path(tmp)
    shutil.copytree(REF / "scripts", root / "scripts")
    (root / ".env").write_text("APP_VERSION=sample\nHTTP_BIND=127.0.0.1:8080\n")
    url = f"http://127.0.0.1:{srv.server_port}"
    env = dict(os.environ, BASE_URL=url, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1",
               APP_VERSION="sample", PYTHONUTF8="1")
    smoke = ["bash", "scripts/smoke.sh"]
    load = [sys.executable, str(REF / "drills/load.py"), url + "/failure", "-n", "5"]
    Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for case, cmd, rc, message in [
            ("valid", smoke, 0, "healthz:"),
            ("health", smoke, 1, "失败 数据库就绪"),
            ("version", smoke, 1, "失败 版本未切换"),
            ("stats", smoke, 1, "失败 统计与列表不一致"),
            ("502-default", load, 1, "502:5"),
            ("502-expected", load + ["--expect", "502", "--require", "502"], 0, "502:5"),
            ("502-required-absent", load + ["--expect", "502,503", "--require", "503"], 1, "缺少 ['503']"),
        ]:
            srv.bad = case
            p = subprocess.run(cmd, cwd=root, env=env, timeout=25, capture_output=True, text=True)
            if p.returncode != rc or message not in p.stdout + p.stderr:
                raise SystemExit(f"FAIL {case} rc={p.returncode}")
            print(f"PASS {case} rc={p.returncode} observed={message}")
    finally:
        srv.shutdown()
print("PROBES 7/7")

