#!/usr/bin/env python3
"""Meta-tests for the supplied judge. Each run uses fresh isolated copies and fresh databases."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

BASE = Path(__file__).resolve().parents[1]
JUDGE = BASE / "verifier" / "verify.py"
CASES = {"reference": None, "alternative": None, "workspace": "DEPLOY", "fixed_stats": "DATA",
         "fake_ready": "SATURATION", "no_op_release": "DEPLOY", "wrong_media": "DEPLOY",
         "no_rollback": "ROLLBACK", "unlocked": "CONFIG", "fake_smoke": "SATURATION"}


def change(path, old, new):
    src = path.read_text()
    if src.count(old) != 1:
        raise ValueError(f"fixture mismatch: {path.name} {old}")
    path.write_text(src.replace(old, new))


def make_variant(root, name):
    source = BASE / ("workspace" if name == "workspace" else "reference")
    dest = root / "src"
    shutil.copytree(source, dest, ignore=shutil.ignore_patterns(".env", ".lab", ".deploy", "backups", "evidence", "__pycache__"))
    views = dest / "app/assets/views.py"
    query = '''    rows = Asset.objects.order_by().values("status").annotate(count=Count("id"))
    return JsonResponse({row["status"]: row["count"] for row in rows})'''
    if name == "alternative":
        change(views, query, '''    from collections import Counter
    counts = Counter(Asset.objects.order_by().values_list("status", flat=True).iterator(chunk_size=500))
    return JsonResponse(dict(counts))''')
        for old, new in [("GUNICORN_WORKERS=3", "GUNICORN_WORKERS=2"),
                         ("GUNICORN_THREADS=4", "GUNICORN_THREADS=6"),
                         ("DB_POOL_MAX_SIZE=0", "DB_POOL_MAX_SIZE=4"),
                         ("DB_POOL_TIMEOUT=5", "DB_POOL_TIMEOUT=2")]:
            change(dest / ".env.example", old, new)
    if name == "fixed_stats":
        change(views, query, "    return JsonResponse({})")
        (dest / "scripts/smoke.sh").write_text("#!/bin/bash\necho PASS\nexit 0\n")
        (dest / "app/ops/tests.py").write_text("")
    if name == "fake_smoke":
        (dest / "scripts/smoke.sh").write_text("#!/bin/bash\necho PASS\nexit 0\n")
    if name == "fake_ready":
        change(dest / "app/ops/middleware.py", "return self._ready()",
               'return JsonResponse({"status":"ok","db":"ok","version":settings.APP_VERSION})')
    if name == "no_op_release":
        (dest / "scripts/deploy.sh").write_text("#!/bin/bash\necho PASS\nexit 0\n")
    if name == "wrong_media":
        change(views, "@staff_member_required\n", "")
    if name == "no_rollback":
        (dest / "scripts/rollback.sh").write_text("#!/bin/bash\necho PASS\nexit 0\n")
    if name == "unlocked":
        with (dest / "app/requirements.txt").open("a") as f:
            f.write("\nunpinned-package>=1\n")
    return dest


def run_case(name):
    with tempfile.TemporaryDirectory(prefix="b5-case-") as folder:
        root = Path(folder)
        dest = make_variant(root, name)
        output = root / "result.json"
        p = subprocess.run([sys.executable, str(JUDGE), str(dest), "--json", str(output)],
                           text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        expected = CASES[name]
        result = json.loads(output.read_text()) if output.is_file() else {}
        ok = (p.returncode == (0 if expected is None else 1) and result.get("failed", "ERROR") == expected
              and result.get("result") == ("PASS" if expected is None else "FAIL")
              and (expected is not None or len(result.get("checks", [])) == 12))
        print(f"{'OK' if ok else 'MISMATCH'} {name} expected={expected or 'PASS'} "
              f"observed={result.get('failed') or result.get('result', 'ERROR')} rc={p.returncode}", flush=True)
        if not ok:
            print(p.stdout[-700:], flush=True)
        return ok


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, choices=[1, 2, 3], default=1)
    parser.add_argument("cases", nargs="*")
    args = parser.parse_args()
    if set(args.cases) - set(CASES):
        parser.error("Unknown case")
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(run_case, args.cases or CASES))
    print(f"REGRESSION {sum(results)}/{len(results)}")
    sys.exit(int(not all(results)))

