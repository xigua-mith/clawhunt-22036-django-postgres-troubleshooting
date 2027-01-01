# B5 · 资产登记系统发布故障

**题号 #13023　难度中等　角色为接手内部系统的部署工程师。** 本目录是完整作答起点，所有业务数据均为虚构。请保留资产登记功能，提交可复现的修复工程、排障报告和运维说明。只在隔离测试机内操作。

## 工单

1. 信息部反馈，当前运行版本的首页偶尔打不开。重建应用容器后有时一直返回 502，重载代理后又能访问。值班人员无法凭故障响应找到对应日志。
2. 人事部反馈，在集中盘点时，查询报数据库连接不足，监控仍显示服务正常。资产总数和按状态统计也对不上。需要定位连接从哪里来，以及长事务、慢查询与锁等待对请求的影响。
3. 新版本合并了两个分支，一个登记序列号，一个添加备注。发布前检查失败。两个分支都要保留，历史资产、已有位置、部门关联和附件不能丢。上线后如发现问题，需要能验证回退和恢复结果。

这些是本题的合成工单。现场由上一版运行快照和待发布工作树组成。根目录的 `app/` 是待修改代码，`.lab/` 仅为运行现场，下一次重置会删除。

## 在新机器上复现

使用 Linux x86-64、Docker Engine 和 Buildx、Compose 插件 2.24.4 或以上、Python 3.10+、Bash、curl、GNU coreutils、grep、sed、awk、tar、flock。建议 4 vCPU、6 GB 内存、15 GB 可用空间。需能拉取 Docker Hub 官方镜像和 PyPI wheel，或预先提供相同版本缓存。使用本地 Docker、空闲的回环端口 18082，清除同名环境变量。不要导入真实数据。

```bash
# 在未修改的 workspace 内运行。up 会生成临时随机凭据并启动旧版。
bash incident.sh up
bash incident.sh status
curl -i http://127.0.0.1:18082/
curl -i http://127.0.0.1:18082/api/stats/
bash incident.sh all
bash incident.sh status
bash incident.sh down
```

`up` 按 `incident/prepare.py` 生成 0004 的旧版本，部署 db、release、web、nginx，写入 2 个部门、20 条资产，其中使用中 12、闲置 5、报废 3。另一个工作树保留待发布变更。`all` 依次执行下列三个子命令。成功复现故障才预期返回 0，修复后不以此脚本作为通过条件。

| 子命令 | 查看内容 |
| --- | --- |
| `bash incident.sh conflict` | 把待发布的 assets 目录只读挂入一次性任务，观察迁移预检 |
| `bash incident.sh pressure` | 100 个读请求、32 并发，输出状态分布、会话和健康状态，重启应用回收现场连接 |
| `bash incident.sh upstream` | 让新 web 使用不同 IP，访问旧代理，记录响应与日志后临时恢复 |
| `bash incident.sh down` | 停掉本次随机命名的项目，删除其测试卷、临时镜像与本目录的 .lab |

需要查日志时，在 down 前执行下面命令。用全新现场复测时先 down 再 up。故障端点仅供本地注入，禁止挂入正常部署。

```bash
( cd .lab && docker compose -p "$(cat project)" -f compose.yaml -f incident/local.yaml logs --tail 35 nginx web db )
```

无外网的评测机可预载 `python:3.12.16-slim-trixie`、`postgres:16.16-bookworm`、`nginx:1.30.9-trixie`。将与 `app/requirements.txt` 哈希匹配的 Linux amd64 / CPython 3.12 全部 wheel 放入 `app/wheelhouse/`，然后再 up。只要有一个 wheel 就会切入离线模式。

## 作答范围与接口契约

从干净副本修改工作树，保留 Django + PostgreSQL、Gunicorn WSGI、Nginx 和 Compose。本题检查已有工程的对外行为与发布协议。可以换统计实现、调整并发、选线程复用或进程连接池、选择 DNS 刷新方式、自定合并节点名称。下列阈值是该合成系统在上述本机条件下的验收约定。

- 保留 `compose.yaml` 的 db、release、web、nginx 四个服务、默认网络、项目隔离、环境变量名与 `b5-web:<版本>` 本地镜像。服务健康检查真实有效，迁移任务成功后再启动应用。只通过 `HTTP_BIND` 映射 Nginx 到本机。默认库名 b5、普通角色 b5_app、管理角色 postgres，启用 pg_stat_statements。不可引用外部卷、主机特权或固定容器名。
- 保留 `assets_asset`、`assets_department` 和现有 Django 模型，0001 至两条 0005 已有历史不改。0002 可空位置列，0003 仅回填空值为“未登记”，0004 收紧约束。两条 0005 前滚都生效，可从 0004 往返并保留原始行。新增字段可使用空字符串默认值。验证多批次数据。交付应能继续应用新的可逆迁移。
- 首页 `/` 返回 200，显示总数、部署版本、按 ID 降序最新 10 个编号和可取的 CSS。`/admin/login/` 提供登录表单。`/api/assets/` 返回 JSON 对象，`results` 为按 ID 降序最多 50 条，支持 `?status=spare` 等精确筛选。行字段保持 `id,tag,name,department,status,location,serial_number,remark`，department 为部门名。`/api/assets/<id>/` 返回同一行，不存在返回 404。`/api/stats/` 按全库实际出现的状态统计，空库返回 `{}`。`seed_demo` 可重复运行，只新增缺失的 20 件演示资产。
- 匿名访问 `/media/<路径>` 返回 302，员工登录后能下载原文件，响应以附件方式发送并防 MIME 嗅探。直连 `/protected-media/` 和演练路由返回 404。响应含单一 `X-Request-ID`，由 8–64 位字母、数字、下划线或短横线组成。代理生成的 502 也要能追踪。代理与应用各输出一行 JSON，含 logger、request_id 和数字 status，代理 logger 沿用 nginx.access。
- `/livez` 不依赖数据库，健康时返回 200 和 `status=ok`。`/healthz` 真实查库，正常返回 200，JSON 含 `status=ok`、`db=ok`、`version`。连接耗尽时仍能访问存活探针，就绪返回 503 和 `db=unavailable`，业务读请求返回 503、Retry-After 和与响应头一致的 request_id。留有管理通道，释放后 35 秒内恢复。web 停止时能观察到 502 和关联日志，换 IP 就绪后 16 秒内原代理自动恢复。
- 保留 `python manage.py db_connections` 的 JSON 输出及 OK/WARN/CRIT 三档退出码 0/1/2。单副本连接预算按 worker 数乘每进程线程数或池上限计算，保留至少 10 个普通运维名额，普通可用总数限 12–97，超级用户另预留 3 个。线程连接复用期限 0–300 秒，启用池时必须为 0。应用会话的锁等待上限在 (0,6] 秒，语句上限大于锁等待且不超过 30 秒，事务空闲上限在 (0,30] 秒。独占锁阻塞读请求应在 7 秒内给出可追踪的 503，释放后恢复。暖机后本机 12 并发、72 个列表与统计请求应全为 200，p95 小于 5 秒，ID 不重复。
- `.env.example` 留空三项必填密钥，随机生成后至少各 24 字符且不相同，文件权限 600，禁止二次初始化覆盖。运行容器内 web 非 root，构建、日志、查询统计和响应不可泄露凭据。关闭调试与外发，保留错误聚合配置位置。使用 `app/requirements.txt` 逐项精确版本和 SHA-256 哈希锁。
- 维持 `scripts/` 的 Bash 命令接口。`init-env.sh` 后执行 `deploy.sh <版本>` 应从空卷启动。`smoke.sh` 判断实际响应。`rollback.sh <版本>` 默认只退代码，`--migrate` 也退结构。`backup.sh <标签>` 末行给出 backups 内的路径，`restore.sh <路径> --yes` 从其恢复。失败时非零退出，不准通过固定响应、删测试、忽略命令失败或重置数据库来掩盖错误。

## 提交内容

提交干净的项目目录、运维 README、变量清单、排障报告、可重复测试及脱敏证据。每个根因都需对应命令或日志、修复与复验，说明监控阈值、临时恢复、回滚丢失范围、并发与部署限制。保留本题说明为 TASK.md 或单独文档。不要提交 .env、.lab、.deploy、备份、wheel、容器卷和个人信息。
