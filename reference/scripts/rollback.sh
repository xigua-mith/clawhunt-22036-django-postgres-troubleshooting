#!/usr/bin/env bash
# 回滚到已部署过的版本。
#   bash scripts/rollback.sh <版本号>             只回滚代码（默认，数据库结构保持不变）
#   bash scripts/rollback.sh <版本号> --migrate   同时把数据库迁移退回该版本（会停机）
. "$(dirname "$0")/lib.sh"
lock_release
target="${1:-}"
[ -n "$target" ] || die "用法：bash scripts/rollback.sh <版本号> [--migrate]。历史版本见 .deploy/history"
[[ "$target" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,60}$ ]] || die "无效版本号"
[ "$#" -eq 1 ] || { [ "$#" -eq 2 ] && [ "$2" = --migrate ]; } || die "不支持的回滚选项"
[ -s ".deploy/$target.migrations" ] || die "没有成功部署记录"
unset APP_VERSION
image_exists "$target" || die "本机没有镜像 b5-web:$target"
current="$(env_get APP_VERSION)"
[ "$target" != "$current" ] || die "当前已经是 $target"

if [ "${2:-}" = "--migrate" ]; then
  heads=".deploy/$target.migrations"
  [ -s "$heads" ] || die "缺少 $heads，无法得知该版本对应的迁移状态"
  log "停止 web 与 nginx，备份数据库"
  docker compose stop nginx web
  bash scripts/backup.sh "before-rollback-$target"
  source_image=$(cat .deploy/schema-version 2>/dev/null || echo "$current")
  image_exists "$source_image" || die "需要包含全部已应用迁移的镜像 $source_image"
  export APP_VERSION="$source_image"
  # 反向迁移必须用「当前」镜像执行：旧镜像里没有新迁移文件，不知道怎么撤销。
  while read -r app name; do
    log "迁移 $app 退回到 $name"
    docker compose run --rm --no-deps release python manage.py migrate "$app" "$name" --noinput </dev/null
  done < "$heads"
  # 目标版本里不存在的 app，需要整体撤销
  while read -r app _; do
    grep -q "^$app " "$heads" && continue
    log "撤销新增 app：$app"
    docker compose run --rm --no-deps release python manage.py migrate "$app" zero --noinput </dev/null
  done < <(applied_heads)
  unset APP_VERSION
  echo "$target" > .deploy/schema-version
fi

log "切换镜像 $current → $target"
env_set APP_VERSION "$target"
docker compose up -d --no-build --wait web nginx
bash scripts/smoke.sh
printf '%s %s (rollback from %s)\n' "$(date +%FT%T%z)" "$target" "$current" >> .deploy/history
log "回滚完成：$target"
