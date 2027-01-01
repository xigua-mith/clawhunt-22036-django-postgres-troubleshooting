#!/usr/bin/env bash
# 在容器里跑单元测试。测试库由超级用户临时创建，跑完删除。
. "$(dirname "$0")/lib.sh"
docker compose up -d --wait db
docker compose run --rm --no-deps -e DB_POOL_MAX_SIZE=0 -e DB_USER=postgres \
  -e DB_PASSWORD="$(env_get POSTGRES_PASSWORD)" web python manage.py test --noinput
