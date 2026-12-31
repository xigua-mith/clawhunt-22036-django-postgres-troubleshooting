# Inventory Service — Django + PostgreSQL 部署交付包

中小企业内部库存系统的可复现部署方案：Nginx → Gunicorn/Django → PostgreSQL。
排障过程与证据见 `REPORT.md` 与 `evidence/`。

## 目录

```
app/                  Django 项目（inventory 应用、锁定依赖、Dockerfile）
deploy/nginx.conf     Nginx 反向代理（超时链、upstream keepalive、静态/媒体）
deploy/gunicorn.conf.py  Gunicorn worker 配置（数量/超时/回收）
docker-compose.yml    db + web + nginx 一键编排（含健康检查）
.env.example          环境变量完整清单（占位符，复制为 .env 后改）
REPORT.md             排障报告：根因、证据、修复、验证
evidence/             实跑日志（双向验证 + 本地全流程验证）
scripts/verify_local.py  无 Docker 时的本地验证脚本
```

## 一键启动（Docker）

```bash
cp .env.example .env
# 编辑 .env：至少改 DB_PASSWORD 与 DJANGO_SECRET_KEY
docker compose up -d --build
curl http://127.0.0.1:8080/healthz/     # {"status":"ok","database":"ok",...}
curl http://127.0.0.1:8080/             # 首页 200
curl http://127.0.0.1:8080/api/products/
```

启动顺序由健康检查保证：db 就绪 → web 迁移/收集静态/种子数据 → nginx 对外。
种子数据幂等，重复启动不会重复插入。

## 无 Docker 本地验证

需要 Python 3.12 与可达的 PostgreSQL（或用 pgserver 起临时实例）：

```bash
python -m venv .venv && .venv/bin/pip install -r app/requirements.txt pgserver
XDG_RUNTIME_DIR=/tmp .venv/bin/python scripts/verify_local.py
```

脚本会起临时真 Postgres，跑迁移、种子、Gunicorn 生产配置，
验证 `/`、`/healthz/`、`/api/products/`，并实演连接泄漏定位恢复
与迁移冲突合并/回滚。参考输出见 `evidence/local-verification.log`。

## 常用运维

```bash
docker compose logs -f web        # JSON 结构化日志
docker compose exec web python manage.py migrate
docker compose exec db psql -U inventory_app -d inventory \
  -c "SELECT state,count(*) FROM pg_stat_activity GROUP BY 1;"
```

## 回滚

代码回滚（保留数据）：

```bash
git checkout <previous-tag>        # 或恢复上一版交付包
docker compose up -d --build web nginx
curl http://127.0.0.1:8080/healthz/
```

迁移回滚（先备份）：

```bash
docker compose exec db pg_dump -U inventory_app inventory > backup.sql
docker compose exec web python manage.py migrate inventory 0001
```

全量恢复（数据也回滚）：停栈后用 `backup.sql` 恢复到空库再启动；
`docker compose down -v` 会删数据卷，仅限确认可丢弃数据时使用。

## 配置要点

- Django 读 `DB_*`，Postgres 镜像读 `POSTGRES_*`，compose 用同一组
  `.env` 变量喂两边，禁止只改一边（原故障根因，见 REPORT 第 0 节）。
- 连接预算：`WEB_CONCURRENCY × WEB_THREADS` = 最大持久连接数，
  扩容前按 REPORT 第 2 节公式校核。
- 超时链：DB 30s < Gunicorn 60s < Nginx 75s，改任一层需同步评估。
- 真实密钥只放 `.env`（已被 .gitignore 排除），不要写进代码或镜像。
