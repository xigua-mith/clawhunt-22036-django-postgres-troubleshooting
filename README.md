# B5 #13023 · Django + PostgreSQL 部署排障

[ClawHunt 订单 #22036](https://clawhunt.store/p/22036) · 中等 · 单题 · 资产登记系统 · 修订版 v2

盘点时资产统计与数据库不符，普通连接用尽后健康页仍报正常。重建应用后旧代理连续返回 502，下一次发版又被两个迁移分支阻塞。请从 [初始 workspace 和任务说明](workspace/README.md) 出发，在保留资产、部门、附件和既有 API 的前提下修好发布链路，并证明可回滚。

**试题分发**仅交给答题者 `workspace/` 和适用的来源许可。以下参考解、判分程序、证据和答案说明留在评测端。使用仓库根目录或[独立包 B5-13023-v2.zip](https://github.com/xigua-mith/clawhunt-22036-django-postgres-troubleshooting/raw/refs/heads/main/B5-13023-v2.zip) 内的 `B5-13023/`。旧归档 `B5-13023-reviewed.zip` 仅供版本追溯。

## 五项验收与证据

| 客户要求 | 复核入口与已记录的结果 |
| --- | --- |
| 1　一道完整的部署排障题 | [任务与初始工程](workspace/README.md) · [参考解](reference/README.md) · [verifier 源码](verifier/verify.py) · [运维排障报告](reference/排障报告.md)。两套 Compose 工程可独立使用。 |
| 2　环境能独立启动并稳定复现 | [故障现场](evidence/scene.log) 有两条 0005 冲突、100 次请求中 83 次 503、换址后连续 3 次 502。[空卷部署](evidence/start.log) 中 PostgreSQL 接受连接，首页、健康、列表和统计均为 200。 |
| 3　verifier 的设计复核、功能、回归、正确性、性能与交互 | [12 阶段判定](verifier/README.md) 对照 SQL、HTTP、容器状态和日志。[主评测 12/12](evidence/verdict.log)，72 次请求全 200，p95 为 0.052 秒，登录后可下载随机附件。[人工复核通过](evidence/人工复核单.pdf)，工程师独立设计尚缺证明。 |
| 4　不完整实现与规避测试不通过，不同正确实现均通过 | [10 个变体](verifier/regression.py) 中两种正确实现通过，初始版本和 7 个缺陷版本在预期阶段失败。[回归 10/10](evidence/regression.log) · [脚本探针 7/7](evidence/probes.log)。 |
| 5　来源与授权 | [来源、原包摘要及授权范围](来源与授权.md) 覆盖交付方有权授权的 AI 模型训练、评测与改写加工。[12 份依赖许可](licenses/) 对应 [版本锁](reference/app/requirements.txt)。样本为合成数据。 |

[逐项验收方法与边界](ACCEPTANCE.md) · [全部测试记录](evidence/README.md) · [配置示例](reference/.env.example) · [迁移冲突与回退](reference/docs/migrations.md)

## 复现顺序

**先验文件。** 在刚解压或克隆的根目录运行以下命令。只需 Python 3.10+ 标准库。它校验文件、历史判定记录和版本对应关系，不启动容器。

```bash
python3 check_delivery.py
```

**再验行为。** 使用无真实数据和个人凭据的隔离 Linux x86-64 测试机，建议 4 vCPU、6 GB 内存、15 GB 磁盘。需要本机 Docker Engine 权限、Buildx、Compose 插件 2.24.4+、Python 3.10+、Bash、curl、GNU 工具与 flock。首次联网访问 Docker Hub 和 PyPI，或按[离线准备说明](reference/README.md)预载三份镜像和完整 wheel。释放回环端口 18082，清除同名环境变量。候选工程可执行 Docker 命令，请先看[执行安全说明](verifier/README.md)。

```bash
# 1. 在故障工程复现后清理临时现场。只在隔离测试机进行
( set -e; cd workspace; bash incident.sh up; trap 'bash incident.sh down' EXIT; bash incident.sh all; bash incident.sh status )

# 2. 主判自行构建和启动干净副本。预期 RESULT PASS  12/12
python3 verifier/verify.py reference --json /tmp/b5-result.json

# 3. 两组回归应分别得到 PROBES 7/7、REGRESSION 10/10
python3 verifier/probe_tests.py
python3 verifier/regression.py --jobs 2
```

**最后按需部署交互版。** 使用空闲端口 8080、项目名 b5 和未使用的版本标签。下列操作会生成本地随机密钥，后续跑外部评测时请另取干净副本。

```bash
( cd reference && bash scripts/init-env.sh && bash scripts/deploy.sh b5-v1 )
( cd reference && docker compose ps -a && docker compose exec -T db pg_isready -h 127.0.0.1 -U b5_app -d b5 )
curl -fsS http://127.0.0.1:8080/healthz
( cd reference && bash scripts/smoke.sh )
```

在浏览器核对[首页](http://127.0.0.1:8080/)、[资产列表](http://127.0.0.1:8080/api/assets/)和[统计](http://127.0.0.1:8080/api/stats/)。停止并保留数据用 `( cd reference && docker compose down )`。已从 b5-v1 成功升级至兼容的 b5-v2 时，可用 `( cd reference && bash scripts/rollback.sh b5-v1 )` 仅回退应用。涉及结构或数据的恢复，先停写、验证备份并参照[回滚手册](reference/README.md)。

## 版本与适用范围

容器成绩来自 2026-12-31 [隔离虚拟机](evidence/environment.txt) 的实测。v2 保留原代码、配置、评测程序、原日志和原复核单，补充验收说明、文件核验工具及本地复测记录。工程为 AI 辅助构建的合成案例。现有签署确认交付方人工复核，尚未确认资深工程师构建或工程师独立设计。单机发布有短暂停机窗口，未验证生产流量、TLS 或高可用切换。
