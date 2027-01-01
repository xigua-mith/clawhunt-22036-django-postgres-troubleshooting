#!/usr/bin/env bash
# F4：每个线程各持有一个长连接，总数超过 max_connections；应用又使用超级用户，把排障入口也占掉。
. "$(dirname "$0")/lib.sh"
STATE="SELECT usename, application_name, state, count(*) FROM pg_stat_activity WHERE backend_type='client backend' GROUP BY 1,2,3 ORDER BY 4 DESC"

up  # 先用普通账号完成数据库初始化
title "修复前：2 worker × 16 线程，CONN_MAX_AGE=600，应用使用超级用户；数据库上限 20"
( export GUNICORN_WORKERS=2 GUNICORN_THREADS=16 DB_CONN_MAX_AGE=600
  export DB_USER=postgres DB_PASSWORD="$(env_get POSTGRES_PASSWORD)"
  up
  load http://nginx/drill/sql?s=0.5 -n 200 -c 32 --expect 200,503 --require 503
  echo; echo "压测已结束，但连接不释放；管理员也登录不进去："
  sleep 3; if sql "$STATE"; then die "演练未耗尽超级用户连接"; fi
  load http://nginx/healthz -n 20 -c 20 --expect 200,503 )
logs web 1 'too many clients|remaining connection slots'
logs db 2 'FATAL'
echo; echo "此时可以先重启应用："
docker compose restart web >/dev/null; sleep 5; sql "$STATE"

title "修复后：交付配置（3 worker × 4 线程，最多 12 个连接），同样的压测"
up
load http://nginx/drill/sql?s=0.5 -n 200 -c 32
sql "$STATE"
expect_exit 1 docker compose exec -T web python manage.py db_connections
count web 'too many clients|remaining connection slots'

title "定位与恢复：故意把线程数调到 10（3 × 10 > 17），应用使用普通账号"
( export GUNICORN_THREADS=10; up
  echo; echo "0. 刚启动、还没有流量，监控命令已经能指出配置超卖："
  expect_exit 1 docker compose exec -T web python manage.py db_connections
  load http://nginx/drill/sql?s=1 -n 90 -c 30 --expect 200,503 --require 503 > "$work_tmp/b5-load.txt" & pid=$!; sleep 3
  echo; echo "1. 压测中，监控命令报 CRIT 并给出数据库的原始报错："
  expect_exit 2 docker compose exec -T web python manage.py db_connections
  echo; echo "2. 应用连接已占满，超级用户仍能登录："
  sql "$STATE"
  wait "$pid"; cat "$work_tmp/b5-load.txt"
  echo; echo "3. 不重启应用，踢掉空闲连接即可立刻腾出名额："
  sql "SELECT count(pg_terminate_backend(pid)) AS terminated FROM pg_stat_activity WHERE usename='$(env_get DB_USER)' AND state='idle'"
  sleep 1; load http://nginx/healthz -n 10 -c 1
  echo; echo "4. 但只要配置仍然超卖（30 > 17），流量一来还会再次占满，根治办法是改回线程数："
  load http://nginx/drill/sql?s=0.5 -n 60 -c 30 --expect 200,503 --require 503 )
