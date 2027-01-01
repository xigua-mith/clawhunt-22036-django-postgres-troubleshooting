#!/usr/bin/env bash
# 端到端验收：复制一份干净代码，用独立项目 b5accept 走完 部署 → 升级 → 回滚 → 恢复。
. "$(dirname "$0")/lib.sh"
trap - EXIT
rmdir "$work_tmp"
export COMPOSE_FILE="${COMPOSE_FILE%:drills/compose.drill.yaml}"
export COMPOSE_PROJECT_NAME="b5accept$$" HTTP_BIND=127.0.0.1:18081
unset PG_MAX_CONNECTIONS
root="$PWD"; copy="$root/.deploy/$COMPOSE_PROJECT_NAME"; base=http://127.0.0.1:18081
cleanup() { cd "$root"; docker compose down -v --timeout 5 >/dev/null 2>&1 || true  # 按项目名清理，不依赖副本里的 .env
  rm -rf "$copy"; }
for version in acc1 acc2 acc3; do
  if image_exists "$version"; then die "已有同名镜像 $version，停止以免覆盖"; fi
done
trap 'cleanup; docker rmi b5-web:acc1 b5-web:acc2 b5-web:acc3 >/dev/null 2>&1 || true' EXIT
cleanup; mkdir -p "$copy"
tar --exclude=./.env --exclude=./.deploy --exclude=./backups --exclude=./evidence -cf - . | tar -C "$copy" -xf -
cd "$copy"
quiet() { grep -vE '^ *$|Container|Network|Volume|Image|^#[0-9]' || true; }
state() { curl -s "$base/healthz"; echo; }
column() { psql_super -d b5 -Atc "SELECT 'audit_code 列数: ' || count(*) FROM information_schema.columns WHERE table_name='assets_asset' AND column_name='audit_code'"; }
total() { psql_super -d b5 -Atc "SELECT '资产数: ' || count(*) FROM assets_asset"; }

title "1. 干净环境首次部署"
echo '$ bash scripts/init-env.sh'; bash scripts/init-env.sh
for key in PYTHON_IMAGE POSTGRES_IMAGE NGINX_IMAGE PIP_INDEX_URL; do # 沿用本机镜像源设置
  value="$(sed -n "s/^$key=//p" "$root/.env")"; [ -z "$value" ] || env_set "$key" "$value"
done
echo '$ bash scripts/deploy.sh acc1'; bash scripts/deploy.sh acc1 2>&1 | quiet
docker compose ps -a --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
docker compose exec -T web python manage.py seed_demo

title "2. 单元测试"
bash scripts/test.sh 2>&1 | grep -E '^(Found|Ran|OK|FAILED)'

title "3. 附件鉴权与错误聚合占位"
docker compose exec -T web python - < drills/check_media_and_sentry.py 2>&1 | grep -v '^{'

title "4. 用同一个请求 ID 串起 Nginx 与应用日志"
rid=$(curl -s -D - -o /dev/null "$base/api/assets/" | tr -d '\r' | sed -n 's/^X-Request-ID: //Ip')
[[ "$rid" =~ ^[A-Za-z0-9_-]{8,64}$ ]] || die "请求 ID 缺失"
echo "响应头 X-Request-ID: $rid"; sleep 1
docker compose logs --no-log-prefix nginx web 2>&1 | grep "$rid"

title "5. 升级到 acc2（新增字段），同时每 0.1 秒探测一次，测量中断时长"
cp drills/migrations/branch_a.py app/assets/migrations/0007_asset_audit_code.py
awk '{print} /db_default="未登记"/ {print "    audit_code = models.CharField(\"盘点码\", max_length=64, default=\"\", db_default=\"\", blank=True)"}' app/assets/models.py > m.tmp && mv m.tmp app/assets/models.py
( while [ ! -e stop ]; do echo "$(date +%s.%N) $(curl -s -o /dev/null -m 2 -w '%{http_code}' $base/livez)"; sleep 0.1; done > probe.txt ) & prober=$!
bash scripts/deploy.sh acc2 2>&1 | quiet
touch stop; wait "$prober"; rm stop
awk '{n++; if ($2!=200) {bad++; if (!first) first=$1; last=$1; seen[$2]++}} END {printf "探测 %d 次，失败 %d 次，中断约 %.1f 秒，状态码:", n, bad, last-first; for (c in seen) printf " %s×%d", c, seen[c]; print ""}' probe.txt
column

title "6. 只回滚代码：新列保留，旧代码仍可读写"
bash scripts/rollback.sh acc1 2>&1 | quiet; column
[[ "$(column)" = *": 1" ]] || die "代码回滚丢列"
docker compose exec -T web python manage.py shell -c "
from assets.models import Asset, Department
print('旧代码写入成功:', Asset.objects.create(tag='AFTER-ROLLBACK', name='x', department=Department.objects.first()).pk)" | tail -n 1

title "7. 前滚到 acc2，再连同数据库迁移一起回滚"
bash scripts/rollback.sh acc2 2>&1 | quiet | tail -n 2
bash scripts/rollback.sh acc1 --migrate 2>&1 | quiet; column
[[ "$(column)" = *": 0" ]] || die "结构没有回退"

title "8. 有迁移冲突的版本 acc3 会被拦下，线上不受影响"
cp drills/migrations/branch_b.py app/assets/migrations/0007_asset_service_note.py
if bash scripts/deploy.sh acc3 > conflict.log 2>&1; then die "冲突发布未被拒绝"; fi
quiet < conflict.log
grep -q 'Conflicting migrations' conflict.log || die "发布失败原因不符"
state | grep -q '"acc1"' || die "旧版本不可用"
state

title "9. 误删数据后从备份恢复"
before=$(total); total; file=$(bash scripts/backup.sh demo); echo "备份：$file"
psql_super -d b5 -c "DELETE FROM assets_asset"; total
bash scripts/restore.sh "$file" --yes 2>&1 | quiet; total
[ "$(total)" = "$before" ] || die "恢复后行数不符"

title "10. 密钥检查"
found=0
for key in DJANGO_SECRET_KEY POSTGRES_PASSWORD DB_PASSWORD; do
  value="$(env_get "$key")"
  if grep -rqF --exclude=.env --exclude-dir=backups -- "$value" .; then echo "$key 出现在代码目录中"; found=1; fi
  if { docker history --no-trunc b5-web:acc1; docker image inspect b5-web:acc1; docker compose logs; } 2>&1 | grep -F -- "$value" >/dev/null; then echo "$key 出现在镜像或日志中"; found=1; fi
done
if psql_super -d b5 -Atc "SELECT query FROM pg_stat_statements" | grep -F -- "$(env_get DB_PASSWORD)" >/dev/null; then echo "DB_PASSWORD 出现在 pg_stat_statements 中"; found=1; fi
[ "$found" = 0 ] || die "检测到密钥泄露"
echo "三个密钥均未出现在代码、镜像历史、镜像配置或日志中；数据库语句统计中也没有应用密码"
docker run --rm b5-web:acc1 sh -ec 'test ! -e /app/.env' || die "镜像包含 .env"
echo "镜像内不存在 /app/.env"
for key in DJANGO_SECRET_KEY DB_PASSWORD POSTGRES_PASSWORD; do
  if env "$key=" docker compose config --quiet >/dev/null 2>&1; then die "$key 留空时未被拒绝"; fi
  echo "空值已拒绝 $key"
done
