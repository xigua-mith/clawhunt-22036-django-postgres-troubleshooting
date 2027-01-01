#!/usr/bin/env bash
# F3：web 容器重建后 IP 变化，Nginx 仍使用启动时解析的旧 IP，持续 502。
. "$(dirname "$0")/lib.sh"

ip_of() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$1"; }
replace_web() { # 重建 web，并让另一个容器先占用它原来的 IP
  old=$(ip_of "${COMPOSE_PROJECT_NAME}"-web-1)
  docker compose rm -sf web >/dev/null 2>&1
  docker run -d --rm --name "${COMPOSE_PROJECT_NAME}"-squatter --network "${COMPOSE_PROJECT_NAME}_default" --ip "$old" \
    --entrypoint sleep "b5-web:$(env_get APP_VERSION)" 300 >/dev/null 2>&1 \
  || docker run -d --rm --name "${COMPOSE_PROJECT_NAME}"-squatter --network "${COMPOSE_PROJECT_NAME}_default" \
    --entrypoint sleep "b5-web:$(env_get APP_VERSION)" 300 >/dev/null
  docker compose up -d --no-build --no-deps --wait web
  [ "$old" != "$(ip_of "${COMPOSE_PROJECT_NAME}"-web-1)" ] || die "未发生 IP 变化，请重试"
  echo "web 旧 IP：$old    新 IP：$(ip_of "${COMPOSE_PROJECT_NAME}"-web-1)"
}
probe() { for i in 1 2 3 4 5; do sleep 2; load_one "$@"; done; }
load_one() { docker compose run --rm --no-deps -T tools http://nginx/ -n 5 -c 1 "$@"; }
cleanup() { docker rm -f "${COMPOSE_PROJECT_NAME}"-squatter >/dev/null 2>&1 || true; }
trap 'cleanup; reset; rm -rf "$work_tmp"' EXIT

title "修复前：upstream 块只在启动时解析域名"
( export NGINX_CONF=./drills/nginx.before.conf; up; load_one; replace_web; probe --expect 502 )
logs nginx 2 'connect\(\) failed|No route|refused|timed out'
echo; echo "临时恢复手段：nginx -s reload 重新解析"
docker compose exec -T nginx nginx -s reload 2>/dev/null; sleep 1; load_one
cleanup

title "修复后：resolver + 变量 proxy_pass，无需任何人工操作"
up; load_one; replace_web; probe
