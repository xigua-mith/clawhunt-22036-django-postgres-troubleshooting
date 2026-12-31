# Django + PostgreSQL 部署排障报告

系统：中小企业内部库存系统（Django 5.2 + PostgreSQL 16 + Gunicorn + Nginx）
症状：服务能起，但偶发 502、数据库连接耗尽、迁移冲突；「在我机器上是好的」。
结论先行：三个症状是同一条链上的三个断点——配置变量名错位导致连错库、
超时链倒置导致 502、连接预算无上限导致耗尽。下面逐项给根因、证据、修复、验证。

证据文件：`evidence/local-verification.log`（本次实跑）、
`evidence/broken-verifier.log` / `evidence/fixed-verifier.log`（故障版/修复版双向验证）、
`evidence/environment.txt`（版本清单）。所有凭据均为占位符/一次性验证值。

---

## 0. 根因一：环境变量名错位，应用连的是「不存在的库」

部署侧（compose / .env）按约定提供 `DB_NAME/DB_USER/DB_PASSWORD/DB_HOST/DB_PORT`，
但原 `settings.py` 读的是 Postgres 镜像自己的 `POSTGRES_*` 变量名，
于是全部回落默认值（host=localhost、user=postgres），web 容器连不上健康的 db 容器。

证据（`evidence/broken-verifier.log`）：注入随机生成的 `DB_*` 后，
settings 仍显示 NAME/USER=postgres、HOST=localhost，连接 `Connection refused`，
verifier 判定 FAIL（退出码 1）。修复版读 `DB_*` 后 11 项检查全 PASS（退出码 0）。

修复：`app/config/settings.py` 统一读 `DB_*`；compose 里用同一组 `.env`
变量同时喂给 db 服务的 `POSTGRES_*` 和 web 服务的 `DB_*`，两边不可能再漂移
（见 `docker-compose.yml` 注释）。这也是「在我机器上是好的」的来源：
本地恰好有 localhost 的 Postgres 时故障被掩盖，容器里立刻暴露。

## 1. 部署链路：Nginx / Worker / 静态文件

文件：`deploy/nginx.conf`、`deploy/gunicorn.conf.py`、`docker-compose.yml`。

- **超时链必须自内向外递增**，否则客户端先看到 502、Django 还在干活：
  DB `statement_timeout=30s` < Gunicorn worker `timeout=60s`
  < Nginx `proxy_read_timeout=75s`。慢查询先在 Django 内以带 JSON 日志的
  500 失败，而不是变成无日志的代理 502。
- **Worker 数量**：`WEB_CONCURRENCY=3`（env 可调，起点公式 2×CPU+1）×
  `WEB_THREADS=2`，gthread 适合 IO 型 CRUD；`max_requests=1000` + jitter
  回收 worker 防内存膨胀且避免同时回收造成瞬时 502；
  Nginx `proxy_next_upstream` 对幂等请求重试一次，吸收 worker 回收瞬间。
- **upstream keepalive 16**：避免每请求新建 TCP 连接，消除突发流量下
  临时端口抖动引起的随机 502。
- **静态/媒体**：Nginx 直接从共享 volume 服务 `/static/`、`/media/`，
  不占用 Django worker；Django 只负责 `collectstatic`。
- **健康检查分层**：db 用 `pg_isready`，web 用 `/healthz/`（含 DB 探测），
  nginx 等 web healthy 才启动，冷启动不再对外 502。

验证：`evidence/local-verification.log` 第 2 节，Gunicorn 按生产配置启动，
`GET /`、`/healthz/`、`/api/products/` 均 200（本机无 Docker，Nginx 层
未实跑，配置为标准 upstream 写法，上线前建议 `nginx -t` + compose 全栈冒烟）。

## 2. 数据库连接管理：预算、回收、耗尽定位与恢复

文件：`app/config/settings.py` DATABASES 段。

- **连接预算显式化**：workers(3) × threads(2) = 最多 6 条持久连接，
  远低于 Postgres 默认 `max_connections=100`（实测见日志第 3 节），
  给管理会话、迁移、第二副本留足余量。扩容时按
  `workers×threads×副本数 + 10 < max_connections×0.8` 校核；
  超过约 50 条需求时引入 PgBouncer（transaction 模式，注意与
  `CONN_MAX_AGE` 配合设为 0）。
- **回收与探活**：`CONN_MAX_AGE=60` 定期回收，`CONN_HEALTH_CHECKS=True`
  复用前探活，消除 DB 重启后「server closed the connection」型 502；
  `connect_timeout=5` 让 DB 不可达时快速失败而非挂满代理超时。
- **服务端护栏**：`statement_timeout=30s`、
  `idle_in_transaction_session_timeout=60s`，长事务/慢查询不再无限占连接；
  `application_name=inventory-web` 让连接来源在 `pg_stat_activity` 一眼可辨。
- **耗尽定位路径**（日志第 4 节实演）：先查
  `SELECT state,count(*) FROM pg_stat_activity WHERE datname=... GROUP BY 1`
  看 `idle in transaction` 是否堆积；再按 `xact_start` 排序找最老事务
  及其 SQL；确认是泄漏后 `pg_terminate_backend(pid)` 终止，
  应用侧靠 health check 自动重连。实演中人为持有 8 条 idle-in-transaction
  会话，终止后 `/healthz/` 立即恢复 200。
- **监控告警建议**：采集 `pg_stat_activity` 连接数/最老事务年龄、
  `pg_stat_statements` Top 慢查询、Nginx 502/504 率、`/healthz` 延迟；
  告警阈值建议：连接使用率 >70%、idle-in-transaction >5 分钟、
  502 率 >1%（5 分钟窗口）。Postgres 侧开
  `log_min_duration_statement=1000` 记录慢查询。

## 3. 迁移冲突：合并、顺序、回滚

日志第 5 节完整实演（临时副本，不影响交付代码）：

1. 两条分支各加一个字段、都依赖 `0001_initial` → `migrate` 直接报
   `Conflicting migrations detected; multiple leaf nodes`（退出码 1），
   这正是多分支合并时的典型冲突，**不要**手改迁移文件硬凑顺序。
2. `python manage.py makemigrations --merge --noinput` 生成 merge 迁移，
   再 `migrate` 成功。
3. 回滚：`python manage.py migrate inventory 0001` 逆序卸载，
   再 `migrate` 前滚恢复，均成功。
4. 顺序原则：结构迁移（加列/改类型）与数据迁移分开提交；
   先加可空列 → 回填数据 → 再加约束（expand/contract），
   保证新旧代码在滚动发布期间都能跑；数据迁移写 `reverse_code`
   或明确标注不可逆并提前备份。
5. 发布纪律：迁移作为独立一步在切流量前执行（多副本时不要每个副本
   都跑 migrate），执行前 `pg_dump` 备份，失败即按 README 回滚。

## 4. 环境一致性：容器 + 锁定依赖 + 密钥外置

- `app/Dockerfile`：`python:3.12-slim` 固定基础镜像，
  `app/requirements.txt` 三个依赖全部 `==` 锁定版本
  （Django 5.2.20 / psycopg 3.3.11 / gunicorn 23.0.0），
  非 root 用户运行。
- `docker-compose.yml`：db/web/nginx 三服务、健康检查、命名 volume，
  DB 不发布宿主机端口。
- 密钥与配置全部走环境变量：根目录 `.env.example` 是完整清单
  （占位符），真实 `.env` 被 `.gitignore` 排除，代码中无硬编码密钥
  （settings 里仅有标注 dev-only 的兜底值，生产由 env 覆盖且
  compose 用 `${VAR:?}` 强制必填，缺失直接拒绝启动）。

## 5. 健康检查、结构化日志、错误聚合

- `GET /healthz/`：探测 DB 并返回延迟，DB 不可达返回 503（有界超时，
  不挂死），供 compose/负载均衡探活。
- 日志：`settings.LOGGING` 输出单行 JSON 到 stdout
  （ts/level/logger/msg/exc），容器日志驱动直接采集；
  `django.request` 与 `django.db.backends` 分开调级。
- 错误聚合：`SENTRY_DSN` 环境变量占位，配置后自动初始化
  （需另装 sentry-sdk，未设为硬依赖）。

## 验收对照

| 验收项 | 结果 | 证据 |
|---|---|---|
| 干净环境启动、健康检查、首页与核心接口 200 | 通过（本地等价实跑） | 日志第 1–2 节：migrate/seed/collectstatic 成功，`/`、`/healthz/`、`/api/products/` 均 200 |
| 连接耗尽/502 可复现定位与恢复 | 通过 | 日志第 4 节：8 条泄漏会话定位、终止、恢复 200；超时链见第 1 节 |
| 迁移冲突可解且有回滚 | 通过 | 日志第 5 节：冲突报错→merge→migrate→回滚 0001→前滚 |
| 无硬编码密钥、依赖锁定 | 通过 | `.env.example` 占位符、compose 必填校验、`requirements.txt` 全锁定 |

已知局限：交付环境无 Docker，证据用真 PostgreSQL 16.2 + 生产同款
Gunicorn 配置在本地生成；Nginx 与 compose 全栈未实跑，
上线前请按 README 做一次 `docker compose up` 冒烟。
`manage.py check --deploy` 剩余 4 条为 HTTPS/HSTS 与示例密钥长度提示，
属部署域名与证书就绪后的配置项，见日志第 1 节。
