#!/usr/bin/env bash
# 由 .env.example 生成 .env，并填入随机密钥。已存在则不覆盖。
SKIP_ENV_CHECK=1
. "$(dirname "$0")/lib.sh"
[ ! -e .env ] || die ".env 已存在，不覆盖"
random() { LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c "$1" || true; }
cp .env.example .env
env_set DJANGO_SECRET_KEY "$(random 64)"
env_set POSTGRES_PASSWORD "$(random 32)"
env_set DB_PASSWORD "$(random 32)"
chmod 600 .env
echo "已生成 .env（权限 600，密钥为随机值）"
