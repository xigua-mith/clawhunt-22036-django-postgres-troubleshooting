#!/usr/bin/env bash
# 用备份覆盖当前数据库。这会丢弃备份之后写入的全部数据。
# 用法：bash scripts/restore.sh <备份文件> --yes
. "$(dirname "$0")/lib.sh"
lock_release
file="${1:-}"
[ -s "$file" ] || die "备份文件不存在或为空：$file"
[ "${2:-}" = "--yes" ] || die "此操作会删除当前数据库内容，确认后加 --yes 重新执行"
db="$(env_get DB_NAME)"; user="$(env_get DB_USER)"
[[ "$db" =~ ^[A-Za-z_][A-Za-z0-9_]*$ && "$user" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "数据库与角色名只支持简单标识符"
docker compose exec -T db pg_restore --list < "$file" > /dev/null || die "备份文件无法读取"
log "停止 web 与 nginx"
docker compose stop nginx web
log "先备份当前状态，以防恢复错文件"
bash scripts/backup.sh before-restore
log "重建数据库并恢复"
psql_super -d postgres -c "DROP DATABASE \"$db\" WITH (FORCE)" -c "CREATE DATABASE \"$db\" OWNER \"$user\""
docker compose exec -T db pg_restore -U postgres -d "$db" --exit-on-error < "$file"
log "启动服务"
docker compose up -d --no-build --wait web nginx
bash scripts/smoke.sh
