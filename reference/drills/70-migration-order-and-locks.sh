#!/usr/bin/env bash
# F7：数据迁移与结构迁移混在一个事务里失败；F8：迁移等锁时堵住全部读请求。
. "$(dirname "$0")/lib.sh"
work=".deploy/drill-assets"
rm -rf "$work"; cp -R app/assets "$work"; chmod -R a+rwX "$work"
run() { docker compose run --rm --no-deps -T -v "./$work:/app/assets" "$@"; }
manage() { printf '\n$ python manage.py %s\n' "$*"; run release python manage.py "$@" 2>&1 | tail -n 6 | cut -c1-300 ; }
up

title "F7 修复前：同一个迁移里先写数据再改表"
cp drills/migrations/mixed.py "$work/migrations/0007_mixed.py"
sed -i.bak 's/"名称", max_length=200/"名称", max_length=300/' "$work/models.py"
result=$(manage migrate --noinput) && die "混写迁移意外成功"
echo "$result"
grep -q "pending trigger events" <<< "$result" || die "错误原因不符"
echo; echo "PostgreSQL 的 DDL 可回滚，所以失败后没有留下半成品："
sql "SELECT (SELECT count(*) FROM assets_asset WHERE tag='MIX-1') AS rows, (SELECT character_maximum_length FROM information_schema.columns WHERE table_name='assets_asset' AND column_name='name') AS name_length"

title "F7 修复后：拆成 0007（数据）与 0008（结构）"
sed '/AlterField/d' drills/migrations/mixed.py > "$work/migrations/0007_add_rows.py"
sed -e '/RunPython/d' -e 's/0006_merge_assets/0007_add_rows/' drills/migrations/mixed.py > "$work/migrations/0008_widen_name.py"
rm "$work/migrations/0007_mixed.py"
manage migrate --noinput
manage makemigrations --check --dry-run
echo; echo "回滚同样可行："
manage migrate assets 0006_merge_assets

title "F8：一个 25 秒的报表查询正在读 assets_asset，此时执行 ALTER TABLE"
lock_case() { # $1 = 迁移的 lock_timeout（毫秒）
  docker compose exec -T db psql -U postgres -d "$(env_get DB_NAME)" -c "BEGIN; SELECT count(*) FROM assets_asset; SELECT pg_sleep(25); COMMIT" >/dev/null 2>&1 & report=$!
  sleep 1
  ( run -e DB_LOCK_TIMEOUT_MS="$1" release python manage.py migrate --noinput 2>&1 | tail -n 1 > "$work_tmp/b5-migrate.txt" || true ) & migrate=$!
  sleep 4
  echo "迁移等锁期间访问首页："
  load http://nginx/ -n 3 -c 3 --expect "$2"
  wait "$report"; wait "$migrate"
  grep -q "$3" "$work_tmp/b5-migrate.txt" || die "锁等待演练结果不符合预期"
  echo "迁移结果：$(cat "$work_tmp/b5-migrate.txt")"
}
echo; echo "修复前：迁移不限制等锁时间（为看清影响，web 的 lock_timeout 也关闭）"
( export DB_LOCK_TIMEOUT_MS=0; up; lock_case 0 503 "OK" )
manage migrate assets 0006_merge_assets
echo; echo "修复后：迁移 lock_timeout=5s"
up; lock_case 5000 200 "lock timeout"
echo; echo "报表结束后重试即可成功："
manage migrate --noinput
rm -rf "$work"
