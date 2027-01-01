#!/bin/bash
# 仅在数据卷首次初始化时执行。应用使用非超级用户，
# 这样连接被占满时，超级用户预留的连接仍可用于登录排障。
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
     -v app_user="$APP_DB_USER" -v app_password="$APP_DB_PASSWORD" -v app_db="$APP_DB_NAME" <<'SQL'
-- 避免明文密码进入 pg_stat_statements 或慢查询日志
SET pg_stat_statements.track = 'none';
SET log_min_duration_statement = -1;
SET log_min_error_statement = 'panic';
CREATE ROLE :"app_user" LOGIN PASSWORD :'app_password';
CREATE DATABASE :"app_db" OWNER :"app_user";
\connect :"app_db"
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
SQL
