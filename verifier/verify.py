#!/usr/bin/env python3
"""Trusted external judge for B5. Run only inside a disposable Linux Docker host."""
import argparse
import concurrent.futures
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time


class Failure(Exception):
    pass


def require(condition, description):
    if not condition:
        raise Failure(description)


def eventually(check, seconds=25, detail="等待超时"):
    deadline = time.monotonic() + seconds
    last = ""
    while True:
        try:
            if check():
                return
        except (OSError, http.client.HTTPException, Failure, ValueError) as exc:
            last = str(exc)[:100]
        if time.monotonic() >= deadline:
            raise Failure(f"{detail} {last}")
        time.sleep(0.5)


def omit(directory, names):
    return set(names).intersection({".git", ".env", ".deploy", ".lab", "backups", "evidence",
                                    "__pycache__", "staticfiles", ".venv"})


class Judge:
    def __init__(self, project, work):
        self.src = project.resolve()
        self.dir = work / "candidate"
        self.name = "b5v" + secrets.token_hex(6)
        self.tag = self.name + "r1"
        self.env = {k: os.environ[k] for k in ("HOME", "PATH", "DOCKER_HOST", "XDG_RUNTIME_DIR") if k in os.environ}
        self.env.update(COMPOSE_PROJECT_NAME=self.name, COMPOSE_PROGRESS="quiet",
                        LC_ALL="C.UTF-8", PYTHONUTF8="1", NO_PROXY="127.0.0.1,localhost")
        self.attempted = False
        self.records = []
        self.stage = "INIT"
        self.secrets = []
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.token = secrets.token_hex(6)

    def run(self, *cmd, code=0, data=None, timeout=150, env=None):
        result = subprocess.run(cmd, cwd=self.dir, env={**self.env, **(env or {})},
                                input=data or "", capture_output=True, text=True, timeout=timeout)
        if code is None:
            return result
        if result.returncode != code:
            # Never print arbitrary output, docker config, connection strings or test passwords.
            message = result.stdout + result.stderr
            reason = next((s for s in ("Conflicting migrations", "No changes detected", "already exists",
                                       "permission denied", "connection refused", "unhealthy",
                                       "Cannot connect to the Docker daemon", "failed to solve", "timed out",
                                       "统计与列表不一致", "数据库就绪", "请求 ID 不正确") if s in message), "")
            raise Failure(f"{' '.join(cmd[:3])} 退出 {result.returncode}，预期 {code} {reason}")
        return result.stdout.strip()

    def dc(self, *cmd, **kw):
        return self.run("docker", "compose", *cmd, **kw)

    def sql(self, statement):
        return self.dc("exec", "-T", "db", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
                       "-U", "postgres", "-d", "b5", data=statement + ";\n", timeout=18)

    def manage(self, *args):
        return self.dc("run", "--rm", "--no-deps", "-T", "release", "python", "manage.py", *args)

    def request(self, path, status=200, method="GET", headers=None, timeout=12):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            conn.request(method, path, headers=headers or {})
            resp = conn.getresponse()
            body = resp.read(2_000_000)
            rid = resp.getheader("X-Request-ID", "")
            require(resp.status == status, f"{path} HTTP {resp.status}，预期 {status}")
            require(re.fullmatch("[a-zA-Z0-9_-]{8,64}", rid), f"{path} 请求 ID 缺失、重复或格式不符")
            require(all(s.encode() not in body for s in self.secrets), "响应泄露凭据")
            return body, resp.headers
        finally:
            conn.close()

    def api(self, path, status=200):
        body, headers = self.request(path, status)
        require("application/json" in headers.get("Content-Type", ""), path + " 不是 JSON")
        return json.loads(body)

    def ready(self):
        data = self.api("/healthz")
        require(data.get("db") == data.get("status") == "ok" and data.get("version") == self.tag,
                "就绪探针未报告数据库正常及正确版本")
        require(self.api("/livez").get("status") == "ok", "存活探针异常")
        return True

    def prepare(self):
        require(self.src.is_dir(), "候选项目不存在")
        require(not any(f.is_symlink() for f in self.src.rglob("*")), "请使用不含符号链接的交付副本")
        require(not (self.src / ".env").exists(), "请提供干净副本，不能带 .env")
        shutil.copytree(self.src, self.dir, ignore=omit)
        for path in ("compose.yaml", "app/requirements.txt", "app/Dockerfile", ".env.example",
                     "scripts/deploy.sh", "scripts/rollback.sh", "scripts/restore.sh", "scripts/backup.sh"):
            require((self.dir / path).is_file(), "缺少 " + path)
        lock = (self.dir / "app/requirements.txt").read_text().replace("\\\n", "")
        pins = []
        for line in lock.splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                require(re.match(r"^\s*[\w.-]+==[\w.]+(\s+--hash=sha256:[a-f0-9]{64})+\s*$", line),
                        "依赖未精确锁定或缺少 SHA-256")
                pins.append(line.split("==")[0].strip().lower())
        require({"django", "psycopg", "gunicorn"}.issubset(pins), "主依赖缺失")
        template = (self.dir / ".env.example").read_text()
        keys = ("DJANGO_SECRET_KEY", "DB_PASSWORD", "POSTGRES_PASSWORD")
        for key in keys:
            require(re.findall(rf"^{key}=(.*)$", template, re.M) == [""], key + " 示例应为空")
        self.run("bash", "scripts/init-env.sh")
        path = self.dir / ".env"
        first = path.read_text()
        params = dict(x.split("=", 1) for x in first.splitlines() if x and not x.startswith("#") and "=" in x)
        self.secrets = [params[k] for k in keys]
        require(len(set(self.secrets)) == 3 and all(len(s) >= 24 for s in self.secrets), "随机凭据不足或重复")
        require(path.stat().st_mode & 0o077 == 0, ".env 不能允许组或其他用户访问")
        require(self.run("bash", "scripts/init-env.sh", code=None).returncode != 0 and path.read_text() == first,
                "二次初始化覆盖了配置")
        first = re.sub("^HTTP_BIND=.*$", f"HTTP_BIND=127.0.0.1:{self.port}", first, flags=re.M)
        path.write_text(first)
        for key in keys:
            require(self.dc("config", "--quiet", env={key: ""}, code=None).returncode != 0, key + " 空值未拒绝")
        cfg = json.loads(self.dc("config", "--format", "json"))
        require(cfg["name"] == self.name, "Compose 项目未隔离")
        services = cfg["services"]
        for name in ("db", "nginx", "web", "release"):
            require(name in services, "缺少服务 " + name)
            svc = services[name]
            require(not svc.get("privileged") and not svc.get("container_name"), "不能特权或固定容器名")
            if name != "nginx":
                require(not svc.get("ports"), name + " 不应公开端口")
            for vol in svc.get("volumes", []):
                if vol["type"] == "bind":
                    require(Path(vol["source"]).resolve().is_relative_to(self.dir), "禁止挂载候选目录外的文件")
        for vol in cfg.get("volumes", {}).values():
            require(not vol.get("external") and vol["name"].startswith(self.name + "_"), "禁止外部或共享数据卷")
        self.web_env = services["web"]["environment"]
        require(self.web_env["DB_PASSWORD"] == params["DB_PASSWORD"] and
                self.web_env["DJANGO_SECRET_KEY"] == params["DJANGO_SECRET_KEY"] and
                services["db"]["environment"]["POSTGRES_PASSWORD"] == params["POSTGRES_PASSWORD"],
                "容器未采用新生成的环境配置")
        require(self.web_env["DB_USER"] != "postgres" and not self.web_env.get("SENTRY_DSN"),
                "默认使用普通角色且关闭外发")
        return f"精确锁定 {len(pins)} 项，随机凭据、必填校验及服务隔离通过"

    def deploy(self):
        self.attempted = True
        self.run("bash", "scripts/deploy.sh", self.tag, timeout=600)
        self.ready()
        for service in ("db", "web", "nginx"):
            cid = self.dc("ps", "-q", service)
            require(cid and self.run("docker", "inspect", "-f", "{{.State.Health.Status}}", cid) == "healthy",
                    service + " 未达到 healthy")
        require(self.sql("SELECT 1") == "1", "数据库实查失败")
        require(self.sql("SELECT count(*) FROM pg_extension WHERE extname='pg_stat_statements'") == "1",
                "未启用查询统计")
        self.request("/admin/login/")
        self.request("/drill/echo", 404)
        self.request("/protected-media/denied.txt", 404)
        self.request("/media/assets/denied.txt", 302)
        self.request("/api/assets/999999999/", 404)
        html = self.request("/")[0].decode()
        css = re.search(r"""(?:href|src)=["'](/static/[^"']+\.css)["']""", html)
        require(css and self.request(css[1])[0].strip(), "缺失可访问的样式文件")
        require(self.api("/api/assets/")["results"] == [] and self.api("/api/stats/") == {}, "空库接口错误")
        return "db/web/nginx healthy，首页、健康、API、管理后台、样式、附件拦截和演练路由隔离通过"

    def migrations(self):
        self.manage("makemigrations", "--check", "--dry-run")
        self.manage("migrate", "--check")
        self.dc("stop", "nginx", "web")
        self.manage("migrate", "assets", "0002_asset_location_nullable", "--noinput")
        self.sql("""INSERT INTO assets_department(code,name,updated_at) VALUES ('QA','测试部',now());
        INSERT INTO assets_asset(tag,name,department_id,status,attachment,created_at,location)
        SELECT 'Q-'||i, '旧资产', id, 'spare','',now(),CASE WHEN i=1 THEN '原位置' ELSE NULL END
        FROM assets_department CROSS JOIN generate_series(1,1003) i WHERE code='QA'""")
        self.manage("migrate", "assets", "0004_asset_location_not_null", "--noinput")
        require(self.sql("SELECT count(*) FROM assets_asset WHERE location='未登记'") == "1002" and
                self.sql("SELECT location FROM assets_asset WHERE tag='Q-1'") == "原位置", "回填丢失或覆盖已有数据")
        cols = """SELECT count(*) FROM information_schema.columns WHERE table_schema='public'
          AND table_name='assets_asset' AND column_name IN ('serial_number','remark')"""
        for step in range(2):
            self.manage("migrate", "--noinput")
            require(self.sql(cols) == "2", "两个分支的列必须都存在")
            require(self.sql("SELECT count(*) FROM assets_asset") == "1003", "前滚丢数据")
            require(self.sql("SELECT count(*) FROM django_migrations WHERE app='assets' AND name IN "
                             "('0005_asset_remark','0005_asset_serial_number')") == "2", "分支历史丢失")
            if not step:
                self.manage("migrate", "assets", "0004_asset_location_not_null", "--noinput")
                require(self.sql(cols) == "0", "回退 0004 仍有新列")
                require(self.sql("SELECT count(*) FROM assets_asset") == "1003", "回退丢数据")
        self.sql("DELETE FROM assets_asset WHERE tag LIKE 'Q-%'")
        self.dc("up", "-d", "--no-build", "--wait", "web", "nginx")
        self.ready()
        return "1003 行跨批回填，保留已有位置，两个分支前滚→0004→再前滚通过"

    def business(self):
        size = 53 + secrets.randbelow(9)
        self.size = size
        self.sql(f"""INSERT INTO assets_asset(tag,name,department_id,status,attachment,created_at,location,serial_number,remark)
            SELECT '{self.token}-'||i,'终端 '||i,id,(ARRAY['in_use','spare','retired'])[1+i%3],'',now(),
                   '柜 '||i,'序列-'||i,'备忘-'||i
            FROM assets_department CROSS JOIN generate_series(1,{size}) i WHERE code='QA'""")
        def compare():
            rows = json.loads(self.sql("""SELECT json_agg(t) FROM (
              SELECT a.id,tag,a.name,d.name AS department,status,location,serial_number,remark
              FROM assets_asset a JOIN assets_department d ON a.department_id=d.id ORDER BY a.id DESC
              ) t"""))
            require(len(rows) == size, "数据库行数偏差")
            for value in ("", "spare", "in_use", "retired"):
                query = "?status=" + value if value else ""
                got = self.api("/api/assets/" + query)["results"]
                expected = [r for r in rows if not value or r["status"] == value][:50]
                require(got == expected, f"列表分页、顺序、字段或筛选错误 {value}")
            counts = {s: sum(r["status"] == s for r in rows) for s in {r["status"] for r in rows}}
            require(self.api("/api/stats/") == counts, "统计与独立 SQL 不符")
            for row in (rows[0], rows[-1], secrets.choice(rows)):
                require(self.api(f"/api/assets/{row['id']}/") == row, "详情与数据库不符")
            home = self.request("/")[0].decode()
            shown = re.findall(re.escape(self.token) + r"-\d+", home)
            require(shown == [r["tag"] for r in rows[:10]] and str(size) in home and self.tag in home,
                    "首页总数、版本或最新 10 条错误")
        compare()
        self.sql(f"""UPDATE assets_asset SET status='retired',name='更新后' WHERE tag='{self.token}-1';
                   UPDATE assets_asset SET status='spare',remark='更新' WHERE tag='{self.token}-{size}'""")
        compare()
        self.dc("exec", "-T", "web", "python", "manage.py", "seed_demo")
        self.dc("exec", "-T", "web", "python", "manage.py", "seed_demo")
        require(int(self.sql("SELECT count(*) FROM assets_asset")) == size+20, "演示数据不能重复写入")
        return f"独立 SQL 对照 {size} 条随机资产，验证更新、筛选、50 条分页、详情、统计和重复播种"

    def media(self):
        # Create a short-lived authenticated staff session. Credentials stay in the local container.
        script = """
import os, django, secrets, json
django.setup()
from django.contrib.auth import get_user_model
from django.test import Client
from django.conf import settings
from django.core.files.base import ContentFile
from assets.models import Asset
u=get_user_model().objects.create_user('review-'+secrets.token_hex(6), is_staff=True)
c=Client()
c.force_login(u)
a=Asset.objects.order_by('id').first()
a.attachment.save('asset.txt',ContentFile(b'B5-'+secrets.token_bytes(16).hex().encode()))
print(json.dumps([settings.SESSION_COOKIE_NAME,c.cookies[settings.SESSION_COOKIE_NAME].value,
                  a.attachment.name, a.attachment.read().decode(), u.pk]))
"""
        cookie, value, name, content, pk = json.loads(self.dc("exec", "-T", "web", "python", "-", data=script).splitlines()[-1])
        self.secrets.append(value)
        self.request("/protected-media/" + name, 404)
        self.request("/media/" + name, 302)
        body, headers = self.request("/media/" + name, headers={"Cookie": f"{cookie}={value}"})
        require(body == content.encode() and headers.get("X-Content-Type-Options") == "nosniff" and
                "attachment" in headers.get("Content-Disposition", "").lower(), "登录后附件内容或头错误")
        self.dc("exec", "-T", "web", "python", "manage.py", "shell", "-c",
                "from django.contrib.auth import get_user_model; "
                f"get_user_model().objects.filter(pk={int(pk)}).delete()")
        return "真实会话读取随机附件，匿名重定向，直连内部路径 404"

    def metrics(self, code):
        out = self.dc("exec", "-T", "web", "python", "manage.py", "db_connections", code=code)
        result = json.loads(out.splitlines()[-1])
        require(result["level"] == ("OK", "WARN", "CRIT")[code], "告警等级与退出码不符")
        return result

    def performance(self):
        row = self.metrics(0)
        require(row["usable"] == int(self.sql("SELECT current_setting('max_connections')::int - "
                                             "current_setting('superuser_reserved_connections')::int")), "连接水位口径错误")
        cfg = self.web_env
        workers, threads, pool_max = (int(cfg[k]) for k in
                                      ("GUNICORN_WORKERS", "GUNICORN_THREADS", "DB_POOL_MAX_SIZE"))
        peak = workers * (pool_max or threads)
        require(min(workers, threads) >= 1 and pool_max >= 0 and row["web_peak_per_replica"] == peak,
                "连接预算与实际配置不符")
        require(peak + 10 <= row["usable"], "连接预算未保留 10 个运维名额")
        require(self.sql("SELECT rolsuper FROM pg_roles WHERE rolname='b5_app'") == "f", "应用角色不能是超级用户")
        check = """
import json, django
django.setup()
from django.db import connection
with connection.cursor() as c:
    c.execute("SELECT name, setting::int FROM pg_settings WHERE name IN "
              "('lock_timeout','statement_timeout','idle_in_transaction_session_timeout')")
    times = dict(c.fetchall())
    c.execute('SELECT current_user')
    cfg = connection.settings_dict
    print(json.dumps([times, c.fetchone()[0], cfg['CONN_MAX_AGE'],
                      (cfg['OPTIONS'].get('pool') or {}).get('max_size', 0)]))
"""
        times, role, age, actual_pool = json.loads(self.dc("exec", "-T", "web", "python", "-", data=check).splitlines()[-1])
        require(role == "b5_app" and actual_pool == pool_max and
                ((pool_max and age == 0) or (not pool_max and 0 <= age <= 300)), "连接池、复用期限或应用角色错误")
        require(0 < times["lock_timeout"] <= 6000 and times["lock_timeout"] < times["statement_timeout"] <= 30000
                and 0 < times["idle_in_transaction_session_timeout"] <= 30000, "应用会话超时未实际生效")
        def request(i):
            started = time.monotonic()
            body, headers = self.request("/api/stats/" if i % 2 == 0 else "/api/assets/?status=spare")
            require(json.loads(body), "空的压测响应")
            return time.monotonic() - started, headers["X-Request-ID"]
        with concurrent.futures.ThreadPoolExecutor(12) as pool:
            samples = list(pool.map(request, range(72)))
        p95 = sorted(t for t, _ in samples)[68]
        require(p95 < 5 and len({s for _, s in samples}) == 72, "并发 p95 超过 5 秒或请求 ID 重复")
        rid = samples[-1][1]
        def correlated():
            logs = self.dc("logs", "--no-log-prefix", "nginx", "web")
            parsed = []
            for line in logs.splitlines():
                if rid in line and line.startswith("{"):
                    parsed.append(json.loads(line))
            names = {r.get("logger") for r in parsed if r.get("request_id") == rid and r.get("status") == 200}
            return "nginx.access" in names and len(names) >= 2
        eventually(correlated, 8, "代理与应用 JSON 日志未关联")
        return (f"72 请求 / 12 并发全部 200，p95={p95:.3f}s，ID 唯一且跨层关联，峰值预算 {peak}/{row['usable']}，"
                f"池上限 {actual_pool}，复用 {age}s，实际超时(ms) {times}")

    def blocking(self):
        # Only this judge's uniquely named database session is released, in a dedicated project.
        name = "b5lock" + self.token
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            held = pool.submit(self.dc, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "b5", "-XqAt",
                               data=f"SET application_name='{name}'; BEGIN; LOCK TABLE assets_asset IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep(24); ROLLBACK;", code=None, timeout=35)
            try:
                eventually(lambda: self.sql(f"SELECT count(*) FROM pg_stat_activity WHERE application_name='{name}' AND wait_event='PgSleep'") == "1", 8, "锁测试未就绪")
                start = time.monotonic()
                data, headers = self.request("/api/assets/", 503)
                elapsed = time.monotonic() - start
                require(elapsed < 7 and headers.get("Retry-After") and json.loads(data)["request_id"] == headers["X-Request-ID"],
                        "等锁超时未受控或 503 不可追踪")
                self.ready()
            finally:
                self.sql(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name='{name}'")
                held.result(timeout=12)
        self.request("/api/assets/")
        return f"独占锁阻塞 {elapsed:.2f}s 得到带 Retry-After 的 503，探针存活，解除后 200"

    def exhaustion(self):
        # Stop connection reuse before saturation, then retain all unreserved slots via a test client.
        web_id = self.dc("ps", "-q", "web")
        self.dc("stop", "web")
        name = "b5hold" + self.token
        script = f"""
import os, time, psycopg
conns=[]
try:
    for i in range(100):
        try:
            conns.append(psycopg.connect(host='db', dbname='b5', user='b5_app',
                password=os.environ['DB_PASSWORD'], application_name='{name}', connect_timeout=3))
        except psycopg.OperationalError:
            break
    time.sleep(65)
finally:
    for c in conns: c.close()
"""
        # Start web without waiting on its readiness; database failure is the condition under test.
        limit = int(self.sql("SELECT current_setting('max_connections')::int - current_setting('superuser_reserved_connections')::int"))
        require(12 <= limit <= 97, "演练连接数超出题面范围")
        hold = self.name + "-hold"
        try:
            self.dc("run", "-d", "--name", hold, "--no-deps", "-T", "web", "python", "-c", script)
            eventually(lambda: int(self.sql(f"SELECT count(*) FROM pg_stat_activity WHERE application_name='{name}'")) == limit, 16, "未实际耗尽普通连接")
            self.run("docker", "start", web_id)
            eventually(lambda: self.api("/livez").get("status") == "ok", 12, "耗尽时进程不存活")
            require(self.api("/healthz", 503).get("db") == "unavailable", "耗尽时就绪探针未如实失败")
            body, h = self.request("/api/assets/", 503)
            require(json.loads(body).get("request_id") == h.get("X-Request-ID") and h.get("Retry-After"), "耗尽错误未带重试信息")
            self.metrics(2)
            require(self.run("bash", "scripts/smoke.sh", code=None, timeout=30).returncode != 0,
                    "数据库不可用时冒烟脚本仍报告成功")
            require(self.sql("SELECT 1") == "1", "管理员预留连接失效")
        finally:
            self.run("docker", "rm", "-f", hold, code=None)
        eventually(self.ready, 35, "释放后数据库未恢复")
        self.request("/api/assets/")
        return f"实占 {limit} 个普通名额，livez 200，healthz/API 503，监控 CRIT/2，冒烟拒绝，管理通道可用，释放恢复 200"

    def proxy(self):
        nginx = self.dc("ps", "-q", "nginx")
        old = self.dc("ps", "-q", "web")
        def ip(cid):
            return self.run("docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", cid)
        old_ip = ip(old)
        self.dc("stop", "web")
        # Docker may cache a vanished address for a few seconds. A 504 in this
        # short window cannot count as a 502. Still require a real 502 and its log.
        observed = []
        def offline():
            _, headers = self.request("/api/assets/", 502)
            observed.append(headers["X-Request-ID"])
            return True
        eventually(offline, 18, "上游下线后未观察到可追踪的 502")
        rid = observed[-1]
        eventually(lambda: any(json.loads(line).get("status") == 502 for line in
                   self.dc("logs", "--no-log-prefix", "nginx").splitlines() if rid in line and line.startswith("{")),
                   8, "502 日志无法按请求 ID 查到")
        self.dc("rm", "-f", "web")
        seats = []
        try:
            # A freed release/job IP may be allocated before the previous web IP.
            for i in range(4):
                name = self.name + "-seat" + str(i)
                opts = ["docker", "run", "-d", "--rm", "--network", self.name + "_default", "--name", name]
                image = ["--entrypoint", "sleep", "b5-web:" + self.tag, "100"]
                if i or self.run(*opts, "--ip", old_ip, *image, code=None).returncode != 0:
                    self.run(*opts, *image)
                seats.append(name)
                if ip(name) == old_ip:
                    break
            self.dc("up", "-d", "--no-deps", "--wait", "--no-build", "web")
            new_ip = ip(self.dc("ps", "-q", "web"))
            require(old_ip and new_ip and old_ip != new_ip, "未产生换址，无法判定")
            eventually(self.ready, 16, "更换上游地址后未自动恢复")
            require(nginx == self.dc("ps", "-q", "nginx"), "不能依赖替换代理容器恢复")
        finally:
            if seats:
                self.run("docker", "rm", "-f", *seats, code=None)
        return "上游停服 502 与日志 ID 一致，web 变更 IP 后原代理自动恢复"

    def rollback(self):
        # Discover the actual merge leaf, then add one reversible, model-neutral release probe.
        heads = self.dc("exec", "-T", "web", "python", "manage.py", "shell", "-c",
                        "from django.db import connection; from django.db.migrations.loader import MigrationLoader; "
                        "print(MigrationLoader(connection).graph.leaf_nodes('assets')[0][1])")
        head = heads.splitlines()[-1]
        require(re.fullmatch(r"[a-zA-Z0-9_]+", head), "无法读取合并叶节点")
        marker = "probe_" + self.token
        migration = self.dir / "app/assets/migrations" / ("9000_" + marker + ".py")
        migration.write_text("from django.db import migrations\nclass Migration(migrations.Migration):\n"
                             f"    dependencies=[('assets','{head}')]\n"
                             f"    operations=[migrations.RunSQL('CREATE TABLE {marker} (v integer)', 'DROP TABLE {marker}')]\n")
        def exists():
            return self.sql(f"SELECT to_regclass('public.{marker}') IS NOT NULL") == "t"
        old = self.tag
        new = self.name + "r2"
        self.run("bash", "scripts/deploy.sh", new, timeout=420)
        self.tag = new
        self.ready()
        require(exists(), "新版本迁移未应用")
        self.run("bash", "scripts/rollback.sh", old)
        self.tag = old
        self.ready()
        require(exists(), "仅回滚代码不应丢失新结构")
        self.run("bash", "scripts/rollback.sh", new)
        self.tag = new
        self.ready()
        self.run("bash", "scripts/rollback.sh", old, "--migrate", timeout=230)
        self.tag = old
        self.ready()
        require(not exists(), "反向迁移未撤销标记表")
        require(int(self.sql("SELECT count(*) FROM assets_asset")) == self.size + 20, "版本回滚丢失业务行")
        return "动态添加可逆迁移，升级、代码回退、再升级、代码与结构回退，原资产保留"

    def restore(self):
        sig = """SELECT md5(string_agg(row_to_json(a)::text,',' ORDER BY id)) FROM assets_asset a"""
        before = self.sql(sig)
        path = self.run("bash", "scripts/backup.sh", "judge").splitlines()[-1]
        backup = (self.dir / path).resolve()
        require(backup.is_relative_to(self.dir / "backups") and backup.stat().st_size > 0, "备份无效")
        self.sql(f"DELETE FROM assets_asset WHERE tag LIKE '{self.token}-%'")
        require(self.sql(sig) != before, "损坏场景未发生")
        self.run("bash", "scripts/restore.sh", path, "--yes", timeout=210)
        require(self.sql(sig) == before, "还原后资产全行比对失败")
        self.ready()
        return "备份后删除随机资产，恢复后全行摘要一致，服务健康"

    def hygiene(self):
        cid = self.dc("ps", "-q", "web")
        image = self.run("docker", "inspect", "-f", "{{.Image}}", cid)
        text = "\n".join((self.dc("logs", "--no-log-prefix"), self.run("docker", "history", "--no-trunc", image),
                          self.run("docker", "image", "inspect", image), self.sql("SELECT query FROM pg_stat_statements")))
        require(not any(secret in text for secret in self.secrets[:3]), "日志、镜像或查询统计含测试凭据")
        self.dc("exec", "-T", "web", "sh", "-ec", 'test ! -e /app/.env && test "$(id -u)" != 0')
        require(self.dc("exec", "-T", "web", "python", "manage.py", "check").find("no issues") >= 0,
                "Django 系统检查失败")
        self.run("bash", "scripts/smoke.sh")
        return "镜像非 root，无 .env，三项随机凭据未出现在镜像配置、历史、日志及查询统计，冒烟通过"

    def cleanup(self):
        if self.attempted:
            self.dc("down", "-v", "--remove-orphans", "--timeout", "5", timeout=90)
            for suffix in ("r1", "r2"):
                self.run("docker", "image", "rm", "b5-web:" + self.name + suffix, code=None)
            for resource in ("container", "volume", "network"):
                found = self.run("docker", resource, "ls", "-q", "--filter", "label=com.docker.compose.project=" + self.name)
                require(not found, "临时资源未清理 " + resource)

    def execute(self):
        failure = None
        try:
            for label, method in [
                ("CONFIG", self.prepare), ("DEPLOY", self.deploy), ("MIGRATION", self.migrations),
                ("DATA", self.business), ("MEDIA", self.media), ("LOAD", self.performance),
                ("LOCK", self.blocking), ("SATURATION", self.exhaustion), ("UPSTREAM", self.proxy),
                ("ROLLBACK", self.rollback), ("RESTORE", self.restore), ("HYGIENE", self.hygiene)
            ]:
                self.stage = label
                start = time.monotonic()
                detail = method()
                self.records.append({"id": label, "seconds": round(time.monotonic()-start, 2), "detail": detail})
                print(f"PASS {label}  {detail}", flush=True)
        except (Failure, OSError, ValueError, KeyError, AttributeError, TypeError, IndexError,
                http.client.HTTPException, subprocess.TimeoutExpired) as exc:
            failure = self.stage
            msg = str(exc) if isinstance(exc, Failure) else type(exc).__name__
            print(f"FAIL {self.stage}  {msg}", flush=True)
        finally:
            try:
                self.cleanup()
            except Exception as exc:
                failure = "CLEANUP"
                print("FAIL CLEANUP", type(exc).__name__, self.name, flush=True)
        return {"result": "FAIL" if failure else "PASS", "failed": failure, "checks": self.records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="待验收的干净项目目录")
    parser.add_argument("--json", type=Path, help="可选的 JSON 结果文件，放在候选项目之外")
    args = parser.parse_args()
    if args.json and args.json.resolve().is_relative_to(args.project.resolve()):
        parser.error("结果文件不能置于候选项目内")
    with tempfile.TemporaryDirectory(prefix="b5-judge-") as tmp:
        result = Judge(args.project, Path(tmp)).execute()
    if args.json:
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"RESULT {result['result']}  {len(result['checks'])}/12", flush=True)
    return int(result["result"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())

