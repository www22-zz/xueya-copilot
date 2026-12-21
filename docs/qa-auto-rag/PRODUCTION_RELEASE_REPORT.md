# 学涯 Copilot 正式上线结果报告（2026-12-20）

- 阶段：正式上线收尾（在用户已认可 `FINAL_RELEASE_READINESS.md` 基础上执行）
- 当前状态：**上线完成，正式服务运行中**
- 约束遵守：未 commit、未 push、未发布 GitHub 版本；保留全部既有未提交修改；生产数据迁移前已完整备份

## 1. 正式服务状态

| 项目 | 结果 |
|---|---|
| 访问地址 | `http://127.0.0.1:4173` |
| 服务进程 | Python/uvicorn 单实例，实际服务 PID `55728`（启动于 2026-12-20 21:21:35） |
| 健康检查 | `GET /api/health` 200，`ok=true`，`engine=deepseek`，`model=deepseek-v4.1-flash`，`instanceId=f60043c9-0876-4506-8fa1-8671c82e9fdb` |
| 资源槽位 | CPU `0/2`、API `0/4`（无残留请求） |
| 数据库状态 | `PRAGMA integrity_check=ok`，当前大小 719,765,504 字节；活跃 jobs=0，pending invocations=0 |
| 进程管理 | 无计划任务/监督进程；通过隐藏 `Start-Process` 启动，日志 `.tmp/xueya-service.out.log` / `.err.log`；重启命令及所需环境变量见 §7 |
| 临时验收账号 | 已创建 `release-smoke-20261220`（用于正式站点浏览器冒烟），随机密码仅存本机 `.tmp/release-smoke-password.txt`，未写入报告或证据；如不需要可后续清理/改密 |

数据目录：`C:\Users\12638\Desktop\web\.xueya-data`

## 2. 实际生效配置

配置文件：`.env`（已备份迁移前版本；并已写入下方标志，重启后无需依赖临时 shell 环境变量即可生效）。

| 配置项 | 实际值 | 说明 |
|---|---|---|
| `XUEYA_QA_AUTO_RAG` | `true` | 按需 RAG 开启 |
| `XUEYA_RETRIEVAL_SNAPSHOT_CACHE` | `true` | 检索快照缓存开启 |
| `XUEYA_RETRIEVAL_PARALLEL` | `true` | 并行检索开启 |
| `XUEYA_EMBEDDING_QUERY_CACHE` | `true` | 查询 Embedding 缓存开启 |
| `XUEYA_EMBEDDING_QUERY_CACHE_TTL_SECONDS` | `600` | 缓存 TTL |
| `XUEYA_EMBEDDING_QUERY_CACHE_MAX_ENTRIES` | `128` | 缓存条目上限 |
| `XUEYA_EMBEDDING_CONNECTION_REUSE` | `true` | Embedding HTTP 连接复用开启 |
| `API_MAX_CONCURRENT` | `4`（默认） | API 槽位 |
| `AI_API_QUEUE_TIMEOUT_SECONDS` | `12`（默认） | API 排队超时 |
| `AI_ANSWER_CACHE_TTL_SECONDS` | `86400` | 原有配置，保留 |
| `XUEYA_REQUIRE_LOCAL_TOKEN` | `true`（默认） | 原有本地 token 保护，保留 |
| `XUEYA_AUTO_IMPORT_STACK` | `true`（默认） | 新账号 Portable 8B 资料自动安装 |
| `XUEYA_AUTO_IMPORT_CORPUS` | `true`（默认） | 新账号 7 文件语料自动安装 |
| `AI_RAG_GENERAL_FALLBACK` | `1` | 原有配置，保留 |

未开启 `evidence_version_fastpath` 等未经本轮验收的实验性优化。

配置备份：
- 迁移前配置：`.xueya-backups/release-20261220-1941/config/.env`（SHA-256 `3d56cb35…b717ec`）
- 备份文件与当前（已更新）配置文件的哈希不同，备份保持迁移前原始内容；未输出任何密钥。

## 3. Portable 便携知识库 8B 修复

- 用隔离副本中已验证的 178 条真实 8B/4096 向量重建了 `materials/stack-queue/portable/vectors.json.gz` 与 `manifest.json`，未调用额外 Embedding。
- `backend/xueya/portable_knowledge.py` 身份校验升级为 `Qwen3-VL-Embedding-8B` / 4096 / `moark-qwen-text-v2`，缓存上限调至 64MB。
- 正式站点新账号 `release-smoke-20261220` 首次 bootstrap 实测：
  - `portableKnowledge`: `status=completed`, `sources=178`, `cachedVectors=178`, `model=Qwen3-VL-Embedding-8B`, `newModelRequests=0`
  - `portableCorpus`: `status=completed`, `sources=518`, `packageSources=518`, `model=Qwen3-VL-Embedding-8B`, `newModelRequests=0`
- 结论：新用户不再安装旧 2B 向量，且 0 次 Embedding 调用。

## 4. 备份、副本演练与生产向量迁移

### 4.1 完整备份（正式数据 + 配置）

- 备份目录：`.xueya-backups/release-20261220-1941/`
  - `data/`：CLI 一致性备份 42 个文件（SQLite 快照 505,110,528 字节 + 原件 + SHA256 manifest），约 579MB
  - `config/.env`：迁移前正式配置副本
- 备份在安全停止正式服务后执行；停止前确认 active jobs=0、pending invocations=0、health active API=0。

### 4.2 完整生产副本演练

- 从备份恢复到 `.tmp/rag-vectors-prod-rehearsal-20261220-1941`（restore 校验 SHA256 与数据库完整性通过）。
- 全量 dry-run：8 作用域、22 文档、21 活动文档；覆盖率 **77.36%**，需重建 3 份文档（2 份《栈与队列知识库》各 178 片段 + 1 份《数据结构_二叉树与遍历.md》27 片段），共 383 个缺失向量；356 个旧 2B 行待清理；有效当前向量 1309 个。
- 为节省费用，`scripts/rebuild_rag_vectors.py` 增加只读 `--seed-vectors-from`：校验隔离副本中同身份、同 textHash、同 dimension 的 8B 向量后复用。
  - 副本 apply：`computed=27`、`reusedFromSeed=356`、实际 Embedding 仅 1 批（27 段，2,150 prompt tokens）
  - 迁移后：覆盖率 **100%**，missing/invalid/stale 全部 0，`ok=true`、`failures=[]`
- 副本业务数据校验：除 3 份目标文档、383 新向量/356 旧向量清理及对应 revision/审计记录外，其余 41 张表既有行、其余实体类型数据逐行哈希一致。

### 4.3 正式生产迁移（隔离停止服务后执行）

- 先对正式库执行停服 dry-run（确认与副本一致），再执行：
  - `scripts/rebuild_rag_vectors.py --data-dir .xueya-data --apply --batch-size 32 --seed-vectors-from .tmp/rag-vectors-isolated`
- 结果：`ok=true`、`stopped=false`、`remaining=0`、`failures=[]`；3 份文档重建完成：
  - `account-4654…` 栈与队列：`computed=0`, `reusedFromSeed=178`, `batches=0`
  - `account-8d96…` 二叉树与遍历：`computed=27`, `reusedFromSeed=0`, `batches=1`
  - `local-user` 栈与队列：`computed=0`, `reusedFromSeed=178`, `batches=0`
- 迁移后核验（并与迁移前备份逐行比较）：原业务表、非目标实体行不变；仅相关文档/向量产生新版本与 742 条 revision、1 条 Embedding invocation 审计；`PRAGMA integrity_check=ok`。

### 4.4 最终正式库向量覆盖率（含迁移后新建的验收账号）

证据：`docs/qa-auto-rag/evidence/production-vector-dryrun-final.json`

| 指标 | 结果 |
|---|---|
| 当前 Embedding 身份 | Moark `Qwen3-VL-Embedding-8B` / 4096 维 / `moark-qwen-text-v2` / revision 1 |
| 检查作用域 | 11 |
| 文档总数 / 活动文档 | 30 / 29 |
| 已就绪文档 | 26 |
| 需重建文档 | **0** |
| 必须向量 / 有效向量 | **2388 / 2388（100.0%）** |
| 缺失 / 无效 / 旧向量行 | **0 / 0 / 0** |
| 兼容向量行 | 2352 |
| 阻塞/跳过文档 | 3 份无活动解析产物的 PDF（0 源片段、0 向量需求，保持原样跳过） |
| 各账号覆盖率 | `account-4654…` 696/696；`account-8d96…` 818/818；`account-baac…`（验收账号）696/696；`local-user` 178/178 |

## 5. 真实浏览器冒烟与真实问答耗时

正式服务真实模型/Embedding，独立 Playwright Chrome；所有写入请求与付费追问推荐由脚本路由守卫拦截。由于上游 API 在整脚本连续运行中出现偶发 60s 超时，最终采用**逐场景隔离运行**（仍为真实生产服务与真实账号），全部最终场景证据均为 `ok=true`、无页面错误、无失败项（部分场景仅有脚本无法读取已消费 SSE 响应体/受保护流式显示的 warning）：

| 场景 | 结果 | 首字/总耗时 | 关键证据 |
|---|---|---|---|
| 主助手普通问答（快速排序） | warn（仅 SSE body 抓取 warning） | 11.0s / 14.2s | `general-chat` 已答、72 字、0 引用、0 页面错误；`production-release-smoke-main-direct.json` |
| 主助手资料问答（哈希冲突） | warn（仅 SSE body warning） | 29.1s / 36.2s | `answered`，595 字，3 个引用，来源 `search-hash(1).md` SH05/SH09；`production-release-smoke-main_material.json` |
| 主助手栈与队列问答 | warn（仅 SSE body warning；protected 占位符合安全策略） | 60.6s / 65.8s | `answered`，310 字，1 个引用，来源 `栈与队列知识库.md > SQ02 栈：栈顶、栈底与后进先出`，答案含 `[平台资料正文受保护]` 允许占位；`production-release-smoke-main_stack_queue.json` |
| 小涯普通问答（天空为什么蓝） | warn（首字显示于 pending 之后，受保护流式策略） | 7.1s / 7.6s | `route=general`, `engine=general-chat`, 0 来源/链接；`production-release-smoke-companion-direct.json` |
| 小涯平台功能问答（算法练习在哪里） | **pass** | 7.6s（预算 15s） | `route=system`, `engine=guide-rag`, 5 个指南来源、真实链接 `#space/practice/hot100`，点击弹窗/导航正常；`production-release-smoke-companion-guide.json` |
| 取消生成 | **pass** | 首字 11.7s，取消观察 15.2s | 点击停止后 UI `cancelled`、停止按钮消失、文本稳定无残留、请求中止已观察，API active `0→0`；`production-release-smoke-cancel.json` |

说明：
- 真实耗时高于隔离基准（如隔离主助手直答约 2–4s、材料约 10–15s），原因是当前外部 DeepSeek/Moark API 延迟明显波动（观察多次 45–60s 超时）；生产代码正确返回不可用/无自动重试，未出现数据损坏或权限问题。
- 安全策略保持不变：含受保护平台资料的账号会对 SSE 正文做完成前缓冲，公开答案中的原文引文显示为 `[平台资料正文受保护]`，来源编号、来源标题/位置与引用相关性仍正确。
- 完整脚本早期失败运行记录（`production-release-smoke-main.json`、`.log`）保留作为上游超时/并行争用排障证据；最终以逐场景 `production-release-smoke-*.json` 为准。

## 6. 回归与验证结果

- 上线阶段修改了共享代码，因此补充了必要针对性回归（未重复此前全量 1486 项实验）：
  - 向量迁移 seed 复用 + 向量一致性：`test_vector_seed_reuse.py` + `test_rag_vector_consistency.py`：**14 passed**
  - 浏览器 scope、auto-RAG、指南上下文/性能、伴随 API：`test_browser_scope_default_platform_docs.py`、`test_qa_auto_rag_routing.py`、`test_qa_auto_rag.py`、`test_guide_context_regression.py`、`test_guide_latency_optimization.py`、`tests_python/test_companion_api.py`：**62 passed**
  - Portable 相关（Agent A 执行）：便携/语料/单文件/跨课 25 passed；向量/缓存/知识库 25 passed
- 生产 API 直连验证（迁移后、冒烟前）：
  - 主助手直答：auto-direct，2.6–3.0s，`modelCalls=1 / ragCalls=0 / embeddingCalls=0`
  - 资料问答：auto-tool，15.3s，2 次模型调用、1 次 RAG、4 来源
  - 栈与队列问答：auto-tool，38.5s，2 次模型调用、1 次 RAG、1 个受保护来源
  - 小涯直答：2.7s；小涯指南：`guide-rag` 本地/指南来源正常
- 生产 dry-run 最终结果：有效向量 2388/2388，coverage 1.0，`jobs=0`、`pending=0`，数据库完整性 ok。

## 7. 本轮代码变更与上线修复

- `materials/stack-queue/portable/vectors.json.gz` + `manifest.json`：升级为真实 8B/4096 178 片段缓存（压缩 4,199,735 字节，未压缩 15,706,329 字节；SHA256 见 manifest）
- `backend/xueya/portable_knowledge.py`：8B/4096 身份校验与缓存容量适配
- `scripts/rebuild_rag_vectors.py`：增加只读 `--seed-vectors-from` 向量复用；适配便携包已是 8B 的 self-test
- `backend/xueya/agent.py`：修复浏览器默认 `documentIds` 被平台公共预设文档误判为“显式缩小资料范围”导致自动 RAG 被旁路的问题（`_own_course_document_ids` + `default_document_scope`）
- `backend/xueya/companion_knowledge.py`：修复系统指南查询把无关历史/页面拼入导致远程 Embedding 超时和指南漏召回；仅明确追问继承上下文
- `backend/xueya/companion_api.py`：指南可选模型润色超时 45s→8s，模型不可用时快速回退本地确定性指南
- `scripts/production_release_smoke.py`：新增正式站点真实浏览器冒烟工具（含写入拦截、逐场景选项、受保护流式取消适配）
- 新增/更新测试：`test_vector_seed_reuse.py`、`test_browser_scope_default_platform_docs.py`、`test_guide_context_regression.py`、`test_portable_knowledge.py`、`test_guide_latency_optimization.py` 等
- 全部修改保留在工作区，未 commit/push。

## 8. 回滚预案（当前未触发）

迁移成功、权限隔离正常、引用/来源正常、正式服务健康，因此**未执行回滚**。如后续需要：

1. 配置回滚：将 `.env` 中新增的 5 项优化/按需 RAG 标志改回 `0`，恢复 `.xueya-backups/release-20261220-1941/config/.env` 中原始值（原配置中这 5 项未设置，按默认关闭）并重启服务。
2. 数据回滚：停止服务，使用 `.xueya-backups/release-20261220-1941/data` 备份恢复到新数据目录（`backend.xueya.cli restore <backup> <new-dir>`），切换 `XUEYA_DATA_DIR` 指向恢复目录，确认健康后启用；不要手工只删新向量，需整体恢复备份，因为文档身份/版本与旧向量在事务中已切换/清理。
3. 备份保留至至少一个稳定发布周期；当前备份完整未改动。

## 9. 剩余风险与后续建议

1. **外部模型/Embedding API 延迟波动**：上线验收期间多次出现 DeepSeek 或 Moark 单次调用 45–60s 超时，导致真实问答耗时波动（主助手 14–66s），但应用均按设计安全降级、无自动重试、无数据损坏；建议持续监控 `AI_TIMEOUT` / `AI_CONNECTION_FAILED` / `AI_UNAVAILABLE` 与调用账本 `errorType`，必要时联系上游或调整超时预算，不要开启无限重试。
2. **受保护资料流式策略**：含平台受保护文档的账号会缓冲 SSE 正文到完成校验后再发布，可能表现为首字延迟或取消时无可读半成品文本；这是既有原文保护策略，本轮未削弱。若产品要求低延迟流式，需要在安全评审下改造为按来源/请求实际受保护情况决定是否缓冲。
3. **临时验收账号**：`release-smoke-20261220` 保留在正式库中；随机密码文件 `.tmp/release-smoke-password.txt` 仅本机、未提交。建议确认后停用/删除或改密。
4. **服务进程未配置系统级守护**：当前通过 `Start-Process` 启动（PID 55728，隐藏窗口，日志 `.tmp/xueya-service.*.log`）；机器重启后需按原方式重新启动：
   ```powershell
   $root="C:\Users\12638\Desktop\web"
   $env:PYTHONUTF8="1"; $env:TEMP="$root\.tmp\xueya-service-temp"; $env:TMP="$root\.tmp\xueya-service-temp"; $env:TMPDIR="$root\.tmp\xueya-service-temp"; $env:PORT="4173"
   $env:XUEYA_QA_AUTO_RAG="1"; $env:XUEYA_RETRIEVAL_SNAPSHOT_CACHE="1"; $env:XUEYA_RETRIEVAL_PARALLEL="1"
   $env:XUEYA_EMBEDDING_QUERY_CACHE="1"; $env:XUEYA_EMBEDDING_QUERY_CACHE_TTL_SECONDS="600"; $env:XUEYA_EMBEDDING_QUERY_CACHE_MAX_ENTRIES="128"; $env:XUEYA_EMBEDDING_CONNECTION_REUSE="1"
   Start-Process -FilePath "$root\.venv\Scripts\python.exe" -ArgumentList "-m","backend.xueya.server" -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput "$root\.tmp\xueya-service.out.log" -RedirectStandardError "$root\.tmp\xueya-service.err.log"
   ```
   （标志已写入 `.env`，上述 env 同时保留与原启动一致；安全停止用 `.venv\Scripts\python.exe -X utf8 -m backend.xueya.cli stop`。）
5. **历史独立脚本仍面向旧 2B 测试缓存**：`scripts/import_validated_vector_cache.py` / `scripts/restore_stack_vectors.py` 未用于本次上线与新用户安装；后续如维护旧测试流程需注意其 2B 假设。
6. **3 份无解析产物的 PDF**：`实验指导书.pdf` 等 3 份文档无活动 artifact/源片段，dry-run 中跳过（0 向量需求）；若用户后续解析/审核这些 PDF，需要正常触发索引，届时生成向量。
7. **Git 工作区状态**：当前存在大量既有未提交 DSH/ZCode 修改（非单纯本轮变更）；按要求未 commit/push，建议后续专门评审后整理提交，避免生产长期直接运行脏工作区。
8. **验收记录 QA**：完整冒烟脚本的 SSE 响应体读取存在 Playwright 限制（`sse_summary_unavailable` warning），但 UI 的答案、引用、来源、状态和取消均有断言通过；真实路由/耗时已另由 API 直连和 dry-run 证据交叉验证。

## 10. 证据索引

- 最终生产状态：`docs/qa-auto-rag/evidence/production-final-status.json`
- 最终覆盖率：`docs/qa-auto-rag/evidence/production-vector-dryrun-final.json`
- 迁移前 dry-run：`production-vector-dryrun-before.json`、`production-vector-dryrun-live-before.json`
- 副本演练：`production-vector-rehearsal-apply.json`、`production-restore-result.json`
- 正式迁移：`production-vector-migration-apply.json`、`production-vector-dryrun-live-after.json`
- 备份结果：`production-backup-result.json`；备份实体：`.xueya-backups/release-20261220-1941/`
- 浏览器最终场景证据：
  - `production-release-smoke-main-direct.json` / `.log`
  - `production-release-smoke-main_material.json` / `.log`
  - `production-release-smoke-main_stack_queue.json` / `.log`
  - `production-release-smoke-companion-direct.json` / `.log`
  - `production-release-smoke-companion-guide.json` / `.log`
  - `production-release-smoke-cancel.json` / `.log`
  - 预检：`production-release-smoke-check.json`
  - Portable 新账号安装：`production-smoke-account.json`
- 此前阶段综合报告：`docs/qa-auto-rag/FINAL_RELEASE_READINESS.md`
