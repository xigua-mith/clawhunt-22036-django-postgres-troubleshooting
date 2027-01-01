# 迁移分叉、回填与回退

## 一、先确认目标库、分支与已有记录

以下命令在隔离副本内运行。确保数据库健康、当前镜像包含要操作的迁移文件。用 `docker compose run --rm --no-deps -T release python manage.py` 调管理命令时使用镜像中的代码，修改宿主机文件后必须重新构建或明确挂载临时副本。不要在正式运行的库上练习删除字段。

```bash
docker compose exec -T web python manage.py showmigrations assets
docker compose exec -T web python manage.py migrate --plan
docker compose exec -T db psql -U postgres -d b5 -c \
  "SELECT app,name,applied FROM django_migrations WHERE app='assets' ORDER BY applied"
```

本题图为 `0001 → 0002 → 0003 → 0004 → {0005_asset_remark, 0005_asset_serial_number} → 0006_merge_assets`。两条 0005 分别增加备注与序列号，依赖相同且字段不重叠。参考解保留原文件，0006 同时依赖两条分支，操作列表为空。数据库默认值让新列存在时旧代码仍能插入。

## 二、从原题的冲突起点生成合并节点

在另一份全新 workspace 中练习，先关闭现场，保证同一主机无同名 b5 项目，使用独立 Compose 名。下面把宿主机 assets 目录挂到临时容器以取回生成文件。仅在已检查具体分支可交换、互不覆盖后使用自动合并。这里仅处理图分叉，其余应用修复见参考解。

```bash
export COMPOSE_PROJECT_NAME="b5merge$$" APP_VERSION="b5merge$$"
bash scripts/init-env.sh
docker compose build web
docker compose up -d --wait db
manage_assets() {
  docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" \
    -v "$PWD/app/assets:/app/assets" release python manage.py "$@"
}
# 单独执行，预期非零且输出 Conflicting migrations
manage_assets makemigrations --check --dry-run
# 逐项核对两个 AddField 后再继续
manage_assets makemigrations assets --merge --noinput
manage_assets migrate --plan
manage_assets migrate --noinput
manage_assets showmigrations assets
manage_assets makemigrations --check --dry-run
docker compose exec -T db psql -U postgres -d b5 -c \
  "SELECT column_name FROM information_schema.columns WHERE table_name='assets_asset' AND column_name IN ('serial_number','remark')"
# 仅对上述可丢弃的测试卷执行。先看反向计划，回到分叉点会删两列
manage_assets migrate assets 0004_asset_location_not_null --plan
manage_assets migrate assets 0004_asset_location_not_null --noinput
manage_assets migrate --noinput
docker compose down -v
unset COMPOSE_PROJECT_NAME APP_VERSION
```

若两个分支增加同名字段，合并图成功仍可能在实际 DDL 上报 already exists。先对照迁移记录和表结构。尚未发布的隔离分支可在文件仍齐全时退到共同父节点，去掉重复变更和失效合并节点，再生成并验证迁移。已在其他环境应用的文件保留，停写备份后按各环境实际状态设计向前修正，先在库副本演练。不要用删除历史记录或盲目 --fake 掩盖差异。

## 三、数据与结构顺序

- 0002 先加可空位置列。0003 使用历史模型，每批取至多 1,000 个空值，单批提交。0004 再设非空和默认值。外部验收写入 1,003 条历史数据，并检查 1,002 条回填及一个原值。真实并发回填前先让写入端兼容，安排停写窗口，避免旧进程继续写 NULL 或与批次更新竞争。
- 回滚 0003 的反向函数不猜测哪些“未登记”曾是 NULL。退回 0002 并不会还原历史空值。再退 0001 会删整列。精确还原只能依赖已验证的快照或备份。
- 写外键数据后直接在同一事务内改表可能触发 pending trigger events。拆开数据操作与结构操作，让前一批先提交。大表变更先查长事务及阻塞链，发布任务设置 5 秒等锁上限，失败后择空闲窗口重试并核对已应用记录。

## 四、可重复证据

在已部署的 reference 中执行 `bash drills/60-migration-conflict.sh` 可观察从 0006 再分出两个 0007、合并、回退及同名字段冲突。执行 `bash drills/70-migration-order-and-locks.sh` 可观察混合迁移失败、拆分成功、等锁超时和重试。`bash drills/90-acceptance.sh` 验证真实镜像切换和恢复。与题目原始双 0005 的独立往返测试分别见 [60](../evidence/60-migration-conflict.txt)、[70](../evidence/70-migration-order-and-locks.txt)、[90](../evidence/90-acceptance.txt) 及 [外部评测](../../evidence/verdict.log)。
