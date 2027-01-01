#!/usr/bin/env bash
# 备份数据库到 backups/。用法：bash scripts/backup.sh [标签]
. "$(dirname "$0")/lib.sh"
[[ "${1:-manual}" =~ ^[a-zA-Z0-9_][a-zA-Z0-9._-]*$ ]] || die "非法备份标签"
file="backups/$(date +%Y%m%d-%H%M%S)-${1:-manual}.dump"
docker compose exec -T db pg_dump -U postgres -Fc "$(env_get DB_NAME)" > "$file.part"
[ -s "$file.part" ] || die "备份文件为空"
mv "$file.part" "$file"
echo "$file"
