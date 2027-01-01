#!/usr/bin/env bash
# F5：一个请求持有行锁去做慢的外部调用，后续更新排队，线程被占满，连首页也打不开。
. "$(dirname "$0")/lib.sh"
BLOCK="SELECT pid, state, wait_event_type AS wait, round(extract(epoch FROM now()-xact_start)) AS tx_s, pg_blocking_pids(pid) AS blocked_by, left(query, 60) AS query FROM pg_stat_activity WHERE application_name='b5-web' AND (state <> 'idle') ORDER BY xact_start LIMIT 4"
scenario() {
  up
  load "http://nginx/drill/hold-tx?s=0" >/dev/null  # 先建好演练用的那一行
  echo; echo "持锁请求 25s（后台），随后 12 个更新请求（后台），再访问首页"
  load "http://nginx/drill/hold-tx?s=25" --expect "$1" > "$work_tmp/b5-hold.txt" & hold=$!; sleep 3
  load "http://nginx/drill/touch" -n 12 -c 12 --expect "$2" --require "$3" > "$work_tmp/b5-touch.txt" & touch=$!; sleep 2
  sql "$BLOCK"
  sql "SELECT count(*) FILTER (WHERE wait_event_type='Lock') AS waiting_lock FROM pg_stat_activity"
  load http://nginx/ -n 5 -c 5
  wait "$hold"; wait "$touch"
  echo; echo "持锁请求："; tail -n 1 "$work_tmp/b5-hold.txt"
  echo "更新请求："; tail -n 1 "$work_tmp/b5-touch.txt"
}
title "修复前：不限制锁等待与事务空闲时间"
( export DB_LOCK_TIMEOUT_MS=0 DB_STATEMENT_TIMEOUT_MS=0 DB_IDLE_IN_TX_TIMEOUT_MS=0 NGINX_CONF=./drills/nginx.before.conf; scenario 200 200 200 )
logs db 1 'still waiting for'

title "修复后：lock_timeout=3s，idle_in_transaction_session_timeout=10s"
scenario 500 200,503 503
logs web 1 'lock timeout'
logs db 1 'idle-in-transaction'
