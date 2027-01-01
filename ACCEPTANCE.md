# #13023 验收方法与证据

对应 [ClawHunt #22036](https://clawhunt.store/p/22036) 的五项标准。命令均从本交付根目录执行。以下数值来自 [2026-12-31 的测试环境](evidence/environment.txt)。复跑比较行为与阈值，随机样本数、时延、IP 和错误比例允许变化。

## 1　题目完整性

**目标**　在迁移冲突、代理换址和并发故障同时存在的资产系统中发布新版本，保留旧数据和接口。答题者提交修改后的独立工程、排障证据和部署回滚步骤。题面给出验收阈值，评测端保留参考答案。

| 核对对象 | 入口与核对方法 |
| --- | --- |
| 任务说明、初始 workspace | 阅读[工单与接口契约](workspace/README.md)。[现场脚本](workspace/incident.sh) 用同一项目构造已运行的 0004 快照，待发布工作树保留冲突的两条 0005。初始化 2 个部门和 20 件资产，SQL 显示使用中 12、闲置 5、报废 3，旧统计只给使用中 12。 |
| 参考解 | 对照 [Compose](reference/compose.yaml)、[Nginx](reference/deploy/nginx/nginx.conf)、[Gunicorn](reference/app/gunicorn.conf.py)、[环境变量](reference/.env.example)、[部署脚本](reference/scripts/deploy.sh)和[报告 F1–F5](reference/排障报告.md)。重建 web 后无需修改代理即可恢复，普通连接耗尽时业务明确降级，迁移可前滚和回退。 |
| 验收程序 | [verify.py](verifier/verify.py) 从宿主端验证候选工程。[regression.py](verifier/regression.py) 创建独立变体。[probe_tests.py](verifier/probe_tests.py) 用回环 HTTP 服务检查冒烟与负载脚本的判定。 |

在干净副本先执行 `python3 check_delivery.py`。它校验清单和原技术版本的一致性，并交叉核对存档记录。动态判分仍须执行下列 Linux 命令。

## 2　独立启动、稳定复现、定位与恢复

按 [README](README.md) 准备 Docker、网络或离线缓存。仅在隔离测试机内执行。初始工程和参考解均有各自的 Compose 与依赖锁，互不挂载。

```bash
(
  set -e
  cd workspace
  bash incident.sh up
  trap 'bash incident.sh down' EXIT
  bash incident.sh conflict
  bash incident.sh pressure
  bash incident.sh upstream
  bash incident.sh status
)
```

| 现象与取证 | 定位与恢复 | 参考解的复核条件 |
| --- | --- | --- |
| [冲突](evidence/manual.log) 输出 multiple leaf nodes，两个 0005 分别增加 remark 和 serial_number | 先确认分支可交换，生成同时依赖两支的 0006。位置列先允许空，再分批补空，最后非空。按[迁移手册第二节](reference/docs/migrations.md)重做合并 | MIGRATION 检查 1,003 行、保留旧位置、退至 0004 再前滚。结构回退会丢弃新增列值，先停写并验证备份 |
| [连接现场](evidence/scene.log) 有 17 个空闲 b5_app 会话、reserved for roles 报错，100 次中 83 次 503，旧健康页仍返回 ok | 现场脚本重启 web 释放连接。参考解 3 个进程各 4 线程、复用 60 秒，12 个名额加 10 个运维名额小于 47。另测进程池模式。[慢事务与锁](reference/evidence/50-long-transaction.txt) 按会话和等待事件排查 | SATURATION 占用 47 个普通名额，/livez 为 200，/healthz 与业务为 503，监控 CRIT 且退出 2，管理通道可用，释放后 35 秒内恢复。LOCK 等待约 3 秒后返回带 Retry-After 的 503 |
| [换址](evidence/scene.log) 后代理仍连旧地址，连续 3 次 502 | 对照 web 新 IP 与旧 upstream，重载后连续 3 次 200。参考解使用 Docker DNS，缓存 1 秒。[空闲连接复用实验](reference/evidence/20-keepalive-race-502.txt) 另测 2,400 次请求中 502 从 24 次减至 0 次 | UPSTREAM 要求观测到 502 和关联日志，换址就绪后保留原代理并在 16 秒内恢复。504 不能替代 502 |

修复后按[首次部署](reference/README.md)从空卷启动。对照 [start.log](evidence/start.log) 检查 db、web、nginx 为 healthy，release 退出 0，pg_isready 接受连接，首页、/healthz、/api/assets/、/api/stats/、登录页和 CSS 均返回 200。诊断时先保留日志和退出码，再停止现场。

## 3　正确性、性能、交互与人工参与范围

```bash
python3 verifier/verify.py reference --json /tmp/b5-reference.json
# 评测外部候选时，用解压后的干净工程目录替代 reference
```

要求退出 0、result 为 PASS、failed 为 null，12 阶段均成功。首个失败阶段可在 JSON 中定位。检测依据及复跑限制见[判分说明](verifier/README.md)。[文本结果](evidence/verdict.log)与[逐阶段 JSON](evidence/verdict.json)一一对应。

- CONFIG、DEPLOY、HYGIENE 查版本哈希、随机密钥、二次初始化保护、数据库可用性、运行身份和泄漏检查。
- MIGRATION、ROLLBACK、RESTORE 实际增量升级、退代码、退结构、再前滚，并在删除随机业务行后用备份恢复，核对所有列摘要。
- DATA、MEDIA 用独立 SQL 核对随机写入的 59 件资产及修改结果，覆盖 50 行上限、状态筛选、详情、首页和统计。员工会话应能读取随机附件，匿名请求跳转，直连受保护目录返回 404。
- LOAD、LOCK、SATURATION、UPSTREAM 查并发、锁等待、连接耗尽、上游故障及自愈。实测 12 并发下 72 个响应均为 200，耗时第 69 小值 0.052 秒，门槛小于 5 秒。请求 ID 跨代理和应用日志可关联。

**人员证据**　[原复核单](evidence/人工复核单.pdf) 记录交付方复核人于 2026-12-31 确认现有方案通过。验收程序由 AI 辅助开发，在候选工程外独立运行。工程师独立设计这一人员条件尚无凭据，自动化结果和原签署均不覆盖该项。

## 4　不同正确实现和有缺陷的实现

```bash
python3 verifier/probe_tests.py
python3 verifier/regression.py --jobs 2
```

若主机内存紧张，用 `--jobs 1` 顺序执行。逐例核对[变体构造](verifier/regression.py)和[实际判定](evidence/regression.log)。错误实现只有在预期阶段被拒绝才算该回归用例通过。

| 变体 | 预期与存档实测 |
| --- | --- |
| reference、alternative | 都通过。前者 SQL 聚合、3 × 4 线程复用，后者 Counter 流式统计、2 × 6 线程、每进程连接池上限 4 |
| workspace、no_op_release、wrong_media | 未修初始工程、伪发布成功、移除附件鉴权均止于 DEPLOY |
| fixed_stats | 固定统计并删除自身单测、伪造冒烟成功，止于 DATA |
| fake_ready、fake_smoke | 恒报就绪或冒烟恒成功，止于 SATURATION |
| unlocked、no_rollback | 浮动依赖止于 CONFIG，空回滚止于 ROLLBACK |

两种正确解通过，八个反例被拒，合计 10/10。另有[脚本探针 7/7](evidence/probes.log)、[Django 单测 9 项](evidence/unit.log)与[九组演练](evidence/drill-run.log)。这些结果覆盖列出的用例，无法据此保证识别所有未知规避方式。

## 5　来源、授权和复核版本

[来源与授权](来源与授权.md)记录原始归档 SHA-256、AI 辅助过程、合成数据、交付方允许客户用于 AI 训练、评测和改写加工的范围。核对 [12 个依赖许可证](licenses/)首页的版本、wheel 文件名和摘要，与[依赖锁](reference/app/requirements.txt)、[实测环境](evidence/environment.txt)匹配。第三方材料保留各自许可。未提供资深工程师构建或真实项目脱敏的证明。

原签署包 `B5-13023-reviewed.zip` 的 SHA-256 为 `c8ba172881017c4947e7dd8598af3701b2772c052487086ee5e4205ec8336ae4`。复核单内的摘要对应更早的复核对象。v2 保留签署包内除总览和清单外全部 172 份文件的原字节，包括原 PDF、技术文件、评测器与测试记录。新增的说明与静态核验工具由 Codex 辅助编写，见[本次复测记录](RECHECK.txt)。
