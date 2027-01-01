#!/usr/bin/env bash
# F1：请求处理时间超过 sync worker 的 timeout，worker 被杀；以及 模拟 worker 被 SIGKILL 终止。
. "$(dirname "$0")/lib.sh"

title "修复前：sync worker，timeout=5s"
( export GUNICORN_WORKER_CLASS=sync GUNICORN_WORKERS=2 GUNICORN_THREADS=1 GUNICORN_TIMEOUT=5 NGINX_CONF=./drills/nginx.before.conf
  up
  echo; echo "A. 阻塞在 C 扩展里 8s：SIGABRT 无法被处理，随后被 SIGKILL，连接中断 → 502"
  load http://nginx/drill/cpu?s=8 --expect 502
  echo; echo "B. 阻塞在 Python 代码里 8s：SIGABRT 能被处理，Gunicorn 返回 500"
  load http://nginx/drill/sleep?s=8 --expect 500 )
logs web 6 'WORKER TIMEOUT|SIGKILL'
logs nginx 1 'prematurely'
logs nginx 2 '"uri":"/drill/(cpu|sleep)"'

title "修复后：交付配置（gthread，timeout=30s，statement_timeout=15s）"
up
load http://nginx/drill/cpu?s=8
load http://nginx/drill/sleep?s=8
echo; echo "慢 SQL 20s：应在 15s 被数据库取消，返回可定位的 503"
load http://nginx/drill/sql?s=20 --expect 503
logs web 1 'db_unavailable'
count nginx '"status":502'

title "无法靠配置消除的情形：模拟 worker 被 SIGKILL 终止。验证能定位、能自愈"
load http://nginx/drill/crash --expect 502
logs web 2 'SIGKILL|Booting worker'
logs nginx 1 '"status":502'
load http://nginx/healthz -n 20 -c 4
