# 运行证据与修改轨迹

2026-12-31，Ubuntu 24.04.5 LTS 隔离虚拟机。测试使用同一套从官方来源取得的 Linux amd64 镜像和哈希匹配的 wheel 缓存。未使用本地替代服务，未访问生产系统。容器地址、耗时、请求 ID、资产样本数、错误分布与时间会随复测变化。部分日志按脚本内 grep、tail、cut 规则摘录，并非全部容器输出。

## 证据索引

| 文件 | 执行内容 | 核对要点 |
| --- | --- | --- |
| [environment.txt](environment.txt) | uname、nproc、free、docker version、compose version、buildx version、docker image inspect、sha256sum | 版本、镜像 ID、12 个 wheel 摘要 |
| [scene.log](scene.log) | workspace 内依次运行 `bash incident.sh up`、`all`、`status`、`down` | 双分支、错误统计、耗尽、换址及临时恢复 |
| [start.log](start.log) | reference 的 `init-env.sh`、`deploy.sh b5-v1`、ps、pg_isready、curl、seed_demo、smoke、db_connections、pip check、nginx -t、showmigrations | 新卷部署，默认 8080，版本与模型一致 |
| [unit.log](unit.log) | `bash scripts/test.sh` | 9 项 Django 测试通过，故意模拟的错误日志为用例输入 |
| [manual.log](manual.log) | [手册第 2 节](../reference/docs/migrations.md)的原题双 0005 分支合并及回退 | 先失败后修复，字段与迁移记录、反向计划和再前滚 |
| [guards.log](guards.log) | 持有 .deploy/operation.lock 后尝试部署、重复标签 b5-v1、未知回滚版本、缺失备份，逐项要求失败，之后重跑 smoke | 四项保护拒绝并保留既有服务 |
| [drill-run.log](drill-run.log) | `bash drills/run-all.sh` | 九组全部完成，逐组输出在 [reference/evidence](../reference/evidence/) |
| [dns-5s-before.txt](dns-5s-before.txt) | 调整前运行 `bash drills/30-stale-upstream-502.sh` | 5 秒缓存版的负面记录，修复后同一脚本结果见 [30 号](../reference/evidence/30-stale-upstream-502.txt) |
| [release-final.log](release-final.log) | 加入同目录文件锁和已有标签保护后，运行 `bash drills/90-acceptance.sh` | 真实登录、模拟错误事件、上线中断、回滚、恢复与密钥检查 |
| [verdict.log](verdict.log) · [verdict.json](verdict.json) | `python3 verifier/verify.py reference --json verdict.json` | 独立 12 阶段和各步耗时 |
| [probes.log](probes.log) | `python3 verifier/probe_tests.py` | 7 个脚本正常及故障用例 |
| [regression.log](regression.log) | `python3 verifier/regression.py --jobs 2` | 两种正确解通过，初始版本及 7 个故意缺陷在预期阶段被拒绝 |

## 处理过程

1. 将资产登记示例分为已运行的 0004 快照与待发布工作树。用旧部署参数、模拟并发和容器换址复现工单。将不同状态写入数据库后发现统计只显示使用中，普通连接耗尽时就绪响应仍显示正常。数据见 scene.log。
2. 合并两个独立新增字段，按 SQL 结果核验列表、详情、首页和统计，调整健康检查和连接预算。针对原有仅判 HTTP 成功码和仅打印错误的检查，增加正文、状态码分布及故障恢复断言。用 probes.log 与 regression.log 核验拒绝能力。
3. 代理改为动态解析后，5 秒有效期在重建早期仍命中旧地址。保留失败记录并调至 1 秒，再跑全套演练。全量演练使用项目 b5proof、版本 proof，主机端口改为 18085，演练端口 18084，以便与另一测试实例分离，业务配置同默认值。最终启用默认端口和新版发布保护再次实测。
4. 独立评测通过临时数据库写入随机业务记录，断开连接、施加锁、强制改变上游地址、添加临时迁移并删除数据，再检查恢复结果。复核另一种正确实现，排除只能接受单一解法的情况。

5. 构建时临时值改为随机生成，Django 单测使用无可用口令的临时用户。对最终脚本单独加入伪冒烟反例，要求真实连接耗尽时冒烟返回非零。重新执行单测、主评测和 10 组变体，使用本轮输出更新对应记录。

## 人工复核与版本对应

2026 年 12 月 31 日，交付方复核人以角色署名确认现有方案人工复核通过。[查看人工复核单](人工复核单.pdf)及[复核范围](../verifier/README.md)。自动化记录对应复核时的技术版本。签署版只更新了文档、复核单与清单，未修改程序、配置及原始测试日志。
