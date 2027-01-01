#!/usr/bin/env bash
# F4 补充：连接全部失效（数据库重启、被踢）后多久恢复。比较「线程长连接」与「进程内连接池」。
. "$(dirname "$0")/lib.sh"
probe() { # 连续探测 /healthz，打印「第几秒:状态码(耗时)」，只列出异常或变慢的
  docker compose exec -T web python - <<'PY'
import os, time, urllib.error, urllib.request
began, bad, total = time.time(), [], 0
while time.time() - began < 25:
    started = time.time()
    try:
        code = urllib.request.urlopen("http://127.0.0.1:8000/healthz", timeout=9).status
    except urllib.error.HTTPError as exc:
        code = exc.code
    except (urllib.error.URLError, TimeoutError):
        code = 0
    total += 1
    cost = time.time() - started
    if code != 200 or cost > 0.5:
        bad.append(f"第{started - began:.1f}秒:{code}(耗时{cost:.1f}s)")
    time.sleep(0.3)
print(f"探测 {total} 次，异常或变慢 {len(bad)} 次  " + "  ".join(bad))
if code != 200 or (os.getenv("DB_POOL_MAX_SIZE", "0") == "0" and len(bad) > 6):
    raise SystemExit("探测未恢复或连续异常过多")
PY
}
scenario() {
  up; load http://nginx/drill/sql?s=0.3 -n 60 -c 12
  echo; echo "第 2 秒重启数据库，持续探测 25 秒："
  ( sleep 2; docker compose restart db ) >/dev/null 2>&1 & pid=$!
  probe; wait "$pid"
}
title "交付配置：每线程长连接 + CONN_HEALTH_CHECKS"
scenario
title "对照：进程内连接池，每 worker 上限 4"
( export DB_POOL_MAX_SIZE=4; scenario )
logs web 4 "couldn't get a connection"
