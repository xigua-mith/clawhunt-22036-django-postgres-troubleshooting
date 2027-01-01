# shellcheck shell=bash
# 演练公共函数。使用独立的 Compose 项目 b5drill，不影响正式环境 b5。
. "$(dirname "${BASH_SOURCE[0]}")/../scripts/lib.sh"
umask 022
export COMPOSE_PATH_SEPARATOR=:
export COMPOSE_FILE="${COMPOSE_FILE:-compose.yaml}:drills/compose.drill.yaml"
export COMPOSE_PROJECT_NAME="b5drill$$" COMPOSE_PROGRESS=quiet
export PG_MAX_CONNECTIONS=20 SENTRY_DSN=""
# 所有宿主机临时输出都落在本轮私有目录。
work_tmp=$(mktemp -d)
export work_tmp
name="$(basename "$0" .sh)"
mkdir -p evidence
exec > >(tee "evidence/$name.txt") 2>&1

image_exists "$(env_get APP_VERSION)" || die "请先执行 bash scripts/deploy.sh"

title() { printf '\n######## %s\n' "$*"; }
show() { printf '\n$ %s\n' "$*"; "$@" || printf '[退出码 %s]\n' "$?"; }
load() { printf '\n$ load.py %s\n' "$*"; docker compose run --rm --no-deps -T tools "$@"; }
expect_exit() {
  local expected=$1 code=0; shift
  "$@" || code=$?
  echo "[退出码 $code]"
  [ "$code" = "$expected" ] || die "预期退出码 $expected，实际 $code"
}
sql() { printf '\npostgres=# %s\n' "$1"; docker compose exec -T db psql -U postgres -d "$(env_get DB_NAME)" -c "$1" 2>&1; }
logs() { # logs <服务> <行数> <正则>
  printf '\n$ docker compose logs %s | grep -E "%s"\n' "$1" "$3"
  docker compose logs --no-log-prefix "$1" 2>&1 | grep -E "$3" | cut -c1-420 | tail -n "$2" || echo "（无匹配）"
}
count() { printf '%s 日志中匹配 "%s" 的行数：' "$1" "$2"; docker compose logs --no-log-prefix "$1" 2>&1 | grep -cE "$2" || true; }
up() { docker compose up -d --no-build --force-recreate --wait web nginx; }
reset() { docker compose --profile tools down -v --remove-orphans --timeout 5 >/dev/null 2>&1 || true; }
trap 'reset; rm -rf "$work_tmp"' EXIT
reset
echo "演练：$name    时间：$(date '+%F %T %z')    镜像：b5-web:$(env_get APP_VERSION)"
