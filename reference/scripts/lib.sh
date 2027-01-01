# shellcheck shell=bash
# 公共函数，由其他脚本 source。
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
umask 077
mkdir -p .deploy backups

log() { printf '\n==> %s\n' "$*"; }
die() { printf '错误：%s\n' "$*" >&2; exit 1; }

[ "${SKIP_ENV_CHECK:-0}" = 1 ] || [ -f .env ] || die "缺少 .env，请先运行 bash scripts/init-env.sh"

env_get() { sed -n "s/^$1=//p" .env | tail -n 1; }
env_set() {
  if grep -q "^$1=" .env; then sed -i.bak "s|^$1=.*|$1=$2|" .env && rm -f .env.bak
  else printf '%s=%s\n' "$1" "$2" >> .env; fi
}
image_exists() { docker image inspect "b5-web:$1" >/dev/null 2>&1; }
lock_release() {
  exec 9>.deploy/operation.lock
  flock -n 9 || die "同一目录已有部署、回滚或恢复在执行"
}
psql_super() { docker compose exec -T db psql -v ON_ERROR_STOP=1 -U postgres "$@"; }

# 输出每个 app 已应用的最后一个迁移，形如 "assets 0004_xxx"
applied_heads() {
  psql_super -d "$(env_get DB_NAME)" -At -F ' ' -c \
    "SELECT DISTINCT ON (app) app, name FROM django_migrations ORDER BY app, applied DESC, id DESC"
}
schema_present() {
  psql_super -d "$(env_get DB_NAME)" -Atc "SELECT to_regclass('django_migrations') IS NOT NULL"
}
