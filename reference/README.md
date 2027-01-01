# 资产登记系统 · 部署与恢复

本题参考实现默认为单机、单副本、HTTP 回环入口。请在隔离的 Linux x86-64 主机上操作，建议 4 vCPU、6 GB 内存和 15 GB 可用磁盘。需要 Docker Engine、Buildx、Compose 插件 2.24.4+、Python 3.10+ 标准库、Bash、curl、GNU sed/grep/awk/tar/coreutils、flock。安装依赖需要访问 Docker Hub 和 PyPI，离线方法见第 2 节。

## 1　首次部署

在干净的 reference 目录，使用能访问本机 Docker 的普通用户。确认 8080 端口、b5 项目名与 b5-web:b5-v1 标签可用，清除 shell 中覆盖 .env 的同名变量。

```bash
bash scripts/init-env.sh && bash scripts/deploy.sh b5-v1
```

初始化生成权限 600 的 .env，拒绝覆盖已有配置。发布顺序为构建、等待 db 健康、检查迁移、备份已有库、运行一次性 release 任务、等待 web 和 nginx 健康、HTTP 冒烟。成功后保存 .deploy/history 与迁移状态。发布、回滚和恢复在同一目录中用 flock 串行执行，多机部署需另行协调。

```bash
docker compose ps -a
docker compose exec -T db pg_isready -h 127.0.0.1 -U b5_app -d b5
curl -fsS http://127.0.0.1:8080/healthz
docker compose exec -T web python manage.py seed_demo
bash scripts/smoke.sh
bash scripts/test.sh
docker compose exec -T web python manage.py db_connections
```

db、web、nginx 应显示 healthy，release 应为 Exited (0)。访问[首页](http://127.0.0.1:8080/)、[列表](http://127.0.0.1:8080/api/assets/)、[统计](http://127.0.0.1:8080/api/stats/)及[后台登录](http://127.0.0.1:8080/admin/login/)。初始库为空，seed_demo 可重复执行，首次加入 20 件在用资产。如需录入不同状态及附件，使用 `docker compose exec web python manage.py createsuperuser` 交互创建测试账号。单元测试用管理员创建和销毁测试库，仅在隔离主机运行。

停止并保留卷用 `docker compose down`，按当前成功版本重启用 `docker compose up -d --no-build --wait web nginx`。重要数据环境禁止 down -v。请保留 .env、.deploy、backups、旧镜像、对应源版本和数据卷。版本脚本不会回退宿主机的 Compose 文件、Nginx 配置或环境变量，这些文件需另行保存。

## 2　依赖和变量

开发和部署使用相同 Dockerfile。12 个包按 `app/requirements.txt` 精确版本及 SHA-256 安装，requirements.in 为上游依赖。构建时收集静态资源，最终 web 进程以 UID 10001 运行。构建临时值只供 collectstatic 加载配置，请勿把真实密码放进构建参数或源 URL。

默认在线安装。离线运行时，在联网的同架构主机执行以下命令，传输镜像归档和完整 wheelhouse 至目标机。交付件不附第三方二进制。

```bash
docker pull python:3.12.16-slim-trixie
docker pull postgres:16.16-bookworm
docker pull nginx:1.30.9-trixie
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/app:/src" -w /src \
  python:3.12.16-slim-trixie python -m pip download --no-cache-dir \
  --only-binary=:all: --require-hashes -r requirements.txt -d wheelhouse
docker save -o /tmp/b5-images.tar python:3.12.16-slim-trixie postgres:16.16-bookworm nginx:1.30.9-trixie
# 在目标机执行
docker load -i /tmp/b5-images.tar
```

`app/wheelhouse/` 有任何 .whl 就走纯离线安装，缺件会失败。整题离线复测时把相同的 wheel 复制到 `../workspace/app/wheelhouse/`。镜像固定补丁标签，如需防止标签漂移，可在 .env 中按上级来源说明锁成 `仓库名@sha256:摘要`。实测采用本地 Docker 驱动。

[变量清单](.env.example)列出默认值和单位。三项必填密钥只在运行时注入。数据库初始化只在空卷执行，修改口令应先由管理员在 psql 中用 `\password b5_app` 或 `\password postgres` 交互改密，再同步安全更新 .env 并重建容器。勿通过删卷改密。保持 DB_NAME、DB_USER 为简单标识符。内部固定 db:5432，release 连接标记 b5-migrate，禁用池并限制等锁 5 秒。仅演练覆盖 DJANGO_ROOT_URLCONF 和 NGINX_CONF。

内部页面和查询接口默认允许访问。正式接入前在可信前置代理实施身份认证和 TLS，限制入口只能经过该代理，清除并重写转发协议头，配置 HTTP_BIND、DJANGO_ALLOWED_HOSTS、DJANGO_CSRF_TRUSTED_ORIGINS 和 DJANGO_BEHIND_TLS=1。默认不外发事件。静态文件使用哈希 URL，媒体文件通过员工鉴权后由 Nginx 内部路径发送。media 卷需要另做与库备份同一时间点的快照。

## 3　升级、回滚与恢复

以下为可依次执行的演示。升级时放入兼容旧结构的新代码，保留项目名和版本记录。镜像标签在整个 Docker 主机共享，使用从未占用的版本。失败后核对发布日志、已应用迁移和旧版兼容性，换新版本号重试。

```bash
cat .deploy/history
bash scripts/deploy.sh b5-v2
bash scripts/rollback.sh b5-v1
bash scripts/smoke.sh
```

默认回滚只切应用镜像，保留新结构。若确实需要退结构，先确认反向操作与数据丢失范围，停写并验证备份。已做上面的代码回退时，先前滚至 b5-v2，再同时退回。若当前已是 b5-v2，直接执行第二行。脚本拒绝切到当前版本。

```bash
bash scripts/rollback.sh b5-v2
bash scripts/rollback.sh b5-v1 --migrate
bash scripts/smoke.sh
```

结构回退会停机、备份并根据迁移快照反向执行，删除新增列会丢掉其中的值。适用本题各应用已合并为单叶的可逆迁移，跨应用复杂依赖请另外演练。操作细节见[迁移手册](docs/migrations.md)。

```bash
file=$(bash scripts/backup.sh manual)
docker compose exec -T db pg_restore --list < "$file" | head
# 下一行仅在确认可覆盖的测试库执行，并确保当前应用镜像与备份兼容
bash scripts/restore.sh "$file" --yes
```

恢复先检查归档目录，停止应用，备份当前库，删除并重建目标库，再导入、重启与冒烟。恢复点后的写入会丢失。若中途失败，保持停写，检查库、备份和镜像后选择原归档或 before-restore 归档恢复。真实环境应额外保留异机备份并演练恢复。

## 4　排障与验收

- [排障报告](排障报告.md)提供各项诊断、命令、实测记录、恢复与告警建议。
- 在已完成第一次部署且使用默认配置的隔离主机运行 `bash drills/run-all.sh`。端口 18080、18081 空闲，镜像 b5-web:acc1、acc2、acc3 未占用。演练在临时项目中故意中断服务、耗尽连接、删除测试数据并清理临时卷，会覆盖本目录 evidence。请在副本执行，避免并行执行多个演练总入口。
- 可单跑 `bash drills/30-stale-upstream-502.sh`、`bash drills/40-db-connections-exhausted.sh` 或 `bash drills/60-migration-conflict.sh`。90 号演练会在干净副本内升级、回滚、恢复并检查密钥。单机切换期间会短暂停机。
- 独立评测使用另一份没有 .env 的干净 reference 副本，从上级运行 `python3 verifier/verify.py reference`。
