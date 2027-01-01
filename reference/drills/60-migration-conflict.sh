#!/usr/bin/env bash
# F6：两个分支都从 0006 派生出 0007，合并代码后出现两个叶子节点，migrate 拒绝执行。
. "$(dirname "$0")/lib.sh"
work=".deploy/drill-assets"
fresh() { rm -rf "$work"; cp -R app/assets "$work"; chmod -R a+rwX "$work"; }
manage() { printf '\n$ python manage.py %s\n' "$*"
  docker compose run --rm --no-deps -T -v "./$work:/app/assets" release python manage.py "$@" 2>&1 | tail -n 14 | cut -c1-300 ; }
reject() {
  local result
  result=$(manage "$@") && die "预期失败的命令成功"
  echo "$result"
  grep -Eq 'Conflicting migrations|already exists' <<< "$result" || die "失败原因不符"
}
columns() { sql "SELECT column_name FROM information_schema.columns WHERE table_name='assets_asset' AND column_name IN ('audit_code','service_note') ORDER BY 1"; }
field_a='    audit_code = models.CharField("盘点码", max_length=64, default="", db_default="", blank=True)'
field_b='    service_note = models.TextField("维护记录", default="", db_default="", blank=True)'
add_field() { awk -v line="$1" '{print} /db_default="未登记"/ {print line}' "$work/models.py" > "$work/m.tmp"; cat "$work/m.tmp" > "$work/models.py"; rm "$work/m.tmp"; }

docker compose up -d --no-build --wait db
fresh; manage migrate --noinput

title "1. 制造冲突：A 分支加 audit_code，B 分支加 service_note，都叫 0007"
cp drills/migrations/branch_a.py "$work/migrations/0007_asset_audit_code.py"
cp drills/migrations/branch_b.py "$work/migrations/0007_asset_service_note.py"
add_field "$field_a"; add_field "$field_b"
reject migrate --noinput
echo; echo "deploy.sh 的检查步骤会在动数据库之前拦下它："
reject makemigrations --check --dry-run

title "2. 解决：确认两边改的不是同一个对象，生成合并迁移"
manage makemigrations assets --merge --noinput
manage migrate --plan
manage migrate --noinput
manage makemigrations --check --dry-run
manage showmigrations assets
columns

title "3. 回滚：退回冲突之前的 0006，两个字段都应消失"
manage migrate assets 0006_merge_assets
columns

title "4. 陷阱：两个分支加了同名字段。--merge 能成功，但 migrate 会失败"
fresh
cp drills/migrations/branch_a.py "$work/migrations/0007_asset_audit_code.py"
cp drills/migrations/branch_b_same_field.py "$work/migrations/0007_asset_audit_code_b.py"
add_field "$field_a"
manage makemigrations assets --merge --noinput
reject migrate --noinput
echo; echo "两条里的第一条其实已经执行成功并留下记录。先看清状态："
manage showmigrations assets
echo; echo "解决：趁两份文件都在，先退回分叉点；再删掉重复的 B 与合并迁移，只保留 A"
manage migrate assets 0006_merge_assets
rm "$work"/migrations/0007_asset_audit_code_b.py "$work"/migrations/0008_merge_*.py
manage migrate --noinput
manage makemigrations --check --dry-run
rm -rf "$work"
