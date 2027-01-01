#!/usr/bin/env bash
# F2：Nginx 复用上游空闲连接，而 Gunicorn 恰好在此刻关闭它（keepalive=2s），偶发 502。
# 典型触发者是约每 2 秒一次的集中请求，例如多个浏览器页面同时定时轮询。
. "$(dirname "$0")/lib.sh"
requests="${REQUESTS:-2400}"

title "修复前：Nginx 复用上游长连接，Gunicorn keepalive=2s（默认值）"
( export GUNICORN_KEEPALIVE=2 NGINX_CONF=./drills/nginx.before.conf
  up; load http://nginx/drill/echo -X POST -n "$requests" -c 40 --gap 1.95,2.05 --burst --expect 200,502 )
count nginx '"status":502'
logs nginx 2 'prematurely|reset by peer|Broken pipe'
logs nginx 1 '"status":502'
echo; echo "应用侧没有任何对应的错误，这是此类 502 的特征："
count web 'WORKER TIMEOUT|"level": "ERROR"'

title "修复后：交付配置，同样的压测"
up
load http://nginx/drill/echo -X POST -n "$requests" -c 40 --gap 1.95,2.05 --burst
count nginx '"status":502'
