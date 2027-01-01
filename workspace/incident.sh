#!/usr/bin/env bash
# 只操作当前副本自己的合成演练库。入口不依赖参考解或验收端。
set -euo pipefail
cd "$(dirname "$0")"
root=$PWD
cmd=${1:-up}
if [ "$cmd" = up ]; then python3 incident/prepare.py; fi
[ -f .lab/project ] || { echo '请先运行 bash incident.sh up'; exit 2; }
cd .lab
export COMPOSE_PROJECT_NAME="$(cat project)"
[[ "$COMPOSE_PROJECT_NAME" =~ ^b5case[a-f0-9]{10}$ ]] || exit 2
export COMPOSE_FILE=compose.yaml:incident/local.yaml COMPOSE_PROGRESS=quiet
export HTTP_BIND=127.0.0.1:18082 APP_VERSION="$COMPOSE_PROJECT_NAME" SENTRY_DSN=""
dc() { docker compose "$@"; }
base=http://127.0.0.1:18082
seed() {
  dc exec -T web python manage.py seed_demo
  dc exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d b5 -c "
    UPDATE assets_asset SET status=CASE WHEN id<=5 THEN 'spare' WHEN id<=8 THEN 'retired' ELSE 'in_use' END;
    SELECT status, count(*) FROM assets_asset GROUP BY 1 ORDER BY 1;"
  curl -fsS "$base/api/stats/"; echo
}
migration() {
  if dc run -T --rm --no-deps -v "$root/app/assets:/app/assets:ro" release \
    python manage.py makemigrations --check --dry-run > conflict.log 2>&1; then
    echo '未检测到冲突，请确认使用原始现场副本'; return 1
  fi
  grep -F 'Conflicting migrations' conflict.log
}
pressure() {
  python3 incident/load.py "$base/_incident/read" -n 100 -c 32 --expect 200,503 --require 503
  dc exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d b5 -c "
    SELECT usename,state,count(*) FROM pg_stat_activity WHERE backend_type='client backend' GROUP BY 1,2;"
  curl -sS "$base/healthz"; echo
  dc logs --no-log-prefix web | grep -i 'remaining connection slots' | tail -n 1 | cut -c1-290
  dc restart web
  for _ in {1..25};do if curl -fsS -o /dev/null "$base/" 2>/dev/null; then return 0; fi; sleep 1;done
  return 1
}
drop_seats() {
  local name
  for name in "${seats[@]}"; do docker rm -f "$name" >/dev/null 2>&1 || true; done
}
stale() {
  local ip next n seat
  ip=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(dc ps -q web)")
  dc rm -sf web >/dev/null
  seats=()
  trap drop_seats EXIT
  for n in 1 2 3 4; do
    seat="$COMPOSE_PROJECT_NAME-seat$n"
    docker run --rm -d --network "${COMPOSE_PROJECT_NAME}_default" --name "$seat" \
      --entrypoint sleep "b5-web:$APP_VERSION" 110 >/dev/null
    seats+=("$seat")
    if [ "$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$seat")" = "$ip" ]; then break; fi
  done
  dc up -d --no-deps --wait --no-build web
  next=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(dc ps -q web)")
  echo "web $ip -> $next"
  [ "$ip" != "$next" ]
  python3 incident/load.py "$base/" -n 3 --expect 502
  dc logs --no-log-prefix nginx 2>&1 | grep -E 'connect\(\) failed|failed .*upstream' | tail -n 1
  dc exec -T nginx nginx -s reload
  sleep 2
  python3 incident/load.py "$base/" -n 3
}
case "$cmd" in
  up)
    bash scripts/init-env.sh
    dc build web > build.log 2>&1 || { tail -n 18 build.log; exit 1; }
    dc up -d --no-build --wait --wait-timeout 140 web nginx
    curl -fsS "$base/healthz"; echo; seed
    echo "已启动合成现场 $base"
    ;;
  pressure) pressure ;;
  upstream) stale ;;
  conflict) migration ;;
  all) migration; pressure; stale ;;
  status) dc ps -a; curl -fsS "$base/healthz";echo ;;
  down)
    dc down -v --remove-orphans
    docker image rm "b5-web:$APP_VERSION" >/dev/null 2>&1 || true
    cd "$root"; [ ! -L .lab ] && rm -rf -- .lab
    ;;
  *) echo "用法：bash incident.sh up|status|conflict|pressure|upstream|all|down"; exit 2 ;;
esac

