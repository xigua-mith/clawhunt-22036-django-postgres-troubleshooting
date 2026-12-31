"""Local evidence harness (no Docker required).

Starts a throwaway real PostgreSQL via pgserver, runs migrations +
seed, boots gunicorn with the production config, and exercises:
  1. GET / , /healthz/ , /api/products/  (expect 200)
  2. pg_stat_activity connection census for application_name
  3. Connection-exhaustion simulation: hold idle-in-transaction
     sessions, show they are visible/killable and the app recovers
  4. Migration-conflict simulation in a scratch copy: two leaf
     migrations -> migrate fails -> makemigrations --merge -> migrate
     OK -> rollback to 0001 -> migrate forward again

Usage: python scripts/verify_local.py  (needs django, psycopg,
gunicorn, pgserver in the venv; pgserver is evidence-only, not an
app dependency). Output is plain text suitable for evidence/.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
PY = sys.executable


def run(cmd, env, cwd=APP, check=True):
    print(f"$ {' '.join(cmd)}")
    p = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True,
                       text=True)
    out = (p.stdout + p.stderr).strip()
    print(out[-3000:] if out else "(no output)")
    print(f"[exit {p.returncode}]")
    if check and p.returncode != 0:
        raise SystemExit(f"FAILED: {' '.join(cmd)}")
    return p


def main():
    import pgserver
    import psycopg

    tmp = tempfile.mkdtemp(prefix="clawhunt-verify-")
    srv = pgserver.get_server(Path(tmp) / "pgdata")
    uri = srv.get_uri()
    print(f"throwaway PostgreSQL: {srv.psql('select version();').strip()}")
    # Create app role/db with random-ish names via superuser connection.
    with psycopg.connect(uri, autocommit=True) as conn:
        conn.execute("CREATE USER inventory_app PASSWORD 'verify-only-pw'")
        conn.execute("CREATE DATABASE inventory OWNER inventory_app")
    # pgserver listens on a unix socket dir; extract it from the URI.
    # uri form: postgresql://postgres:@/postgres?host=/tmp/.../pgdata
    host = uri.split("host=")[-1]
    env = dict(os.environ)
    env.update({
        "DB_NAME": "inventory", "DB_USER": "inventory_app",
        "DB_PASSWORD": "verify-only-pw", "DB_HOST": host,
        "DB_PORT": "5432", "DJANGO_SECRET_KEY": "verify-only-secret",
        "DJANGO_DEBUG": "0", "DJANGO_ALLOWED_HOSTS": "*",
        "WEB_CONCURRENCY": "3", "WEB_THREADS": "2",
    })

    print("\n== 1. migrate + seed + collectstatic ==")
    run([PY, "manage.py", "migrate", "--noinput"], env)
    run([PY, "manage.py", "seed_data"], env)
    run([PY, "manage.py", "seed_data"], env)  # idempotent
    run([PY, "manage.py", "collectstatic", "--noinput"], env)
    run([PY, "manage.py", "check", "--deploy"], env, check=False)

    print("\n== 2. gunicorn boot + HTTP checks ==")
    genv = dict(env, PYTHONPATH=str(APP))
    proc = subprocess.Popen(
        [PY, "-m", "gunicorn", "config.wsgi:application",
         "--config", str(ROOT / "deploy" / "gunicorn.conf.py"),
         "--bind", "127.0.0.1:18000"],
        cwd=APP, env=genv, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(
                    "http://127.0.0.1:18000/healthz/", timeout=2)
                break
            except Exception:
                time.sleep(0.3)
        for path in ["/", "/healthz/", "/api/products/"]:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:18000{path}", timeout=5) as r:
                body = r.read().decode()
                print(f"GET {path} -> {r.status} {body[:300]}")
                assert r.status == 200, path

        print("\n== 3. connection census (pg_stat_activity) ==")
        with psycopg.connect(uri, autocommit=True) as conn:
            rows = conn.execute(
                "SELECT application_name, state, count(*) "
                "FROM pg_stat_activity WHERE datname='inventory' "
                "GROUP BY 1,2 ORDER BY 1,2").fetchall()
            for row in rows:
                print(row)
            maxc = conn.execute("SHOW max_connections").fetchone()[0]
            print(f"max_connections={maxc}")

            print("\n== 4. connection-exhaustion simulation ==")
            # Hold 8 idle-in-transaction sessions (leaked connections),
            # the classic slow-query/long-transaction failure mode.
            holders = []
            app_uri = (f"postgresql://inventory_app:verify-only-pw@"
                       f"/inventory?host={host}")
            for i in range(8):
                c = psycopg.connect(app_uri)
                c.execute("BEGIN")
                c.execute("SELECT pg_sleep(0.01)")
                holders.append(c)
            rows = conn.execute(
                "SELECT state, count(*) FROM pg_stat_activity "
                "WHERE datname='inventory' GROUP BY 1").fetchall()
            print("during simulated leak:", rows)
            # Diagnosis query from REPORT.md: longest idle-in-transaction
            rows = conn.execute(
                "SELECT pid, state, "
                "now()-xact_start AS xact_age, left(query,60) "
                "FROM pg_stat_activity "
                "WHERE state='idle in transaction' "
                "ORDER BY xact_start LIMIT 5").fetchall()
            for row in rows:
                print("idle-in-txn:", row)
            # Recovery: terminate the leaked sessions.
            n = conn.execute(
                "SELECT count(pg_terminate_backend(pid)) "
                "FROM pg_stat_activity "
                "WHERE datname='inventory' "
                "AND state='idle in transaction'").fetchone()[0]
            print(f"terminated {n} leaked sessions")
            for c in holders:
                try:
                    c.close()
                except Exception:
                    pass
        # App must still answer after recovery.
        with urllib.request.urlopen(
                "http://127.0.0.1:18000/healthz/", timeout=5) as r:
            print(f"GET /healthz/ after recovery -> {r.status} "
                  f"{r.read().decode()[:200]}")
            assert r.status == 200
    finally:
        proc.terminate()
        try:
            out, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
        print("\n-- gunicorn log tail --")
        print("\n".join(out.splitlines()[-15:]))

    print("\n== 5. migration-conflict simulation (scratch copy) ==")
    scratch = Path(tmp) / "app-copy"
    shutil.copytree(APP, scratch,
                    ignore=shutil.ignore_patterns(
                        "__pycache__", "staticfiles", "media"))
    mig = scratch / "inventory" / "migrations"
    template = (
        "from django.db import migrations, models\n\n\n"
        "class Migration(migrations.Migration):\n"
        "    dependencies = [('inventory', '0001_initial')]\n"
        "    operations = [migrations.AddField(\n"
        "        model_name='product', name='{name}',\n"
        "        field=models.CharField(max_length=50, default=''))]\n"
    )
    (mig / "0002_branch_a.py").write_text(template.format(name="note_a"))
    (mig / "0002_branch_b.py").write_text(template.format(name="note_b"))
    # Fresh DB for the conflict demo.
    with psycopg.connect(uri, autocommit=True) as conn:
        conn.execute("CREATE DATABASE inventory_conflict "
                     "OWNER inventory_app")
    cenv = dict(env, DB_NAME="inventory_conflict")
    print("-- migrate with two leaf migrations (expect failure) --")
    run([PY, "manage.py", "migrate", "--noinput"], cenv,
        cwd=scratch, check=False)
    print("-- makemigrations --merge --")
    run([PY, "manage.py", "makemigrations", "--merge", "--noinput"],
        cenv, cwd=scratch)
    print("-- migrate after merge --")
    run([PY, "manage.py", "migrate", "--noinput"], cenv, cwd=scratch)
    print("-- rollback to 0001_initial --")
    run([PY, "manage.py", "migrate", "inventory", "0001"], cenv,
        cwd=scratch)
    print("-- migrate forward again --")
    run([PY, "manage.py", "migrate", "--noinput"], cenv, cwd=scratch)

    srv.cleanup()
    shutil.rmtree(tmp, ignore_errors=True)
    print("\nALL CHECKS DONE")


if __name__ == "__main__":
    main()
