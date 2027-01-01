#!/usr/bin/env bash
# 构建 → 迁移检查 → 备份 → 迁移 → 启动 → 冒烟。用法：bash scripts/deploy.sh [版本号]
. "$(dirname "$0")/lib.sh"
lock_release
version="${1:-$(date +%Y%m%d%H%M%S)}"
[[ "$version" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,60}$ ]] || die "版本号只能包含字母、数字和 _ . -"
# 「上一版本」取最近一次部署成功的，而不是 .env 里可能失败过的版本
previous="$(tail -n 1 .deploy/history 2>/dev/null | cut -d' ' -f2 || true)"
if [ -f ".deploy/$version.migrations" ]; then
  die "版本 $version 已部署过，不能覆盖。请换一个版本号；要切回旧版本用 scripts/rollback.sh"
fi

image_exists "$version" && die "本机已存在 b5-web:$version。为避免覆盖，请换一个版本号"
export APP_VERSION="$version"
log "构建 b5-web:$version（上一个成功版本：${previous:-无}）"
docker compose build web

log "启动数据库"
docker compose up -d --wait db

log "检查迁移：不允许存在冲突或遗漏"
docker compose run --rm --no-deps release python manage.py makemigrations --check --dry-run \
  || die "迁移检查未通过，尚未切换应用版本。处理方法见 docs/migrations.md"

schema=$(schema_present) || die "无法检查已有数据库，不跳过备份"
if [ "$schema" = t ]; then
  log "备份数据库"
  bash scripts/backup.sh "before-$version"
fi

log "迁移并启动服务"
env_set APP_VERSION "$version"
echo "$version" > .deploy/schema-version
if docker compose up -d --wait --remove-orphans web nginx && bash scripts/smoke.sh; then
  applied_heads > ".deploy/$version.migrations"
  printf '%s %s\n' "$(date +%FT%T%z)" "$version" >> .deploy/history
  log "部署完成：$version"
else
  docker compose ps -a
  docker compose logs --tail 30 release web
  if [ -n "$previous" ] && image_exists "$previous"; then
    die "部署失败。回滚命令：bash scripts/rollback.sh $previous"
  fi
  die "部署失败，且没有可回滚的旧版本"
fi
