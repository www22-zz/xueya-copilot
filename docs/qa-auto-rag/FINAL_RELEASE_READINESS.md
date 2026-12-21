# 学涯 Copilot 最终修复与并行验收报告（FINAL_RELEASE_READINESS）

- 日期：2026-12-20
- 工作分支：`codex/fix-learning-load-acceptance`（基于既有工作区，保留全部 DSH/ZCode 未提交修改；未 commit、未 push、未 deploy）
- 验证环境：隔离临时数据目录与临时 SQLite；未修改 `.xueya-data` 生产数据库、正式配置或正式服务
- 唯一最终交付报告：本文件

## 0. 结论摘要

**代码与隔离验收结论：满足上线条件（Conditional Go）。** 必须在上线窗口先完成生产库《栈与队列知识库》及缺失向量的迁移（先备份、副本演练、再 apply），并按推荐配置开启按需 RAG 与已有检索优化项。生产库和正式配置本轮按要求**未改动**，因此“当前生产数据已修复”不能宣称。

关键结果：

- **全量后端回归（最终代码）**：`1486 passed, 3 skipped in 657.66s`（修复前基线 `1485 passed, 3 skipped in 1177.28s`）。
- **全量前端回归**：`115 passed, 0 failed`。
- **15 条真实路由验收**：13 pass / 2 warn / 0 fail；r04 单次调用 answered，r20 首个来源恢复为《栈与队列知识库》SQ02，r31 从 46.1s 降至 **1.12s** 且 0 次模型调用。
- **A/B/C 真实性能基准**：按需 RAG 直答平均约 1.9s（强制 RAG 约 8.6s，减少约 78% 延迟；材料题因多一次决策调用约 10.1s，较强制 RAG 约 8.0s 增加约 2.1s）。
- **真实浏览器验收**：主助手直答/工具问答、小涯直答/工具问答、取消与资源释放 **5/5 通过**。
- **隔离向量重建**：生产副本上《栈与队列知识库》178/178 源片段使用真实 8B 模型重建成功（6 批，0 失败，覆盖率 0%→100%，旧 2B 行已清理）；有效 8B 向量复用未重算。
- **已有优化隔离验证**：11/11 项检查通过；真实 Embedding 探测冷调用 1135ms → 同查询缓存命中 0.3ms，2 次不同查询只创建 1 个连接，API 槽位释放为 0。

## 1. 子 Agent 实际分工与并行执行情况

### 1.1 并行能力与编排

- 实际可用能力：ZCode 多子 Agent 并行（6 个 general-purpose 子 Agent 同时运行）+ 主 Agent 集成/共享文件修改 + 独立 Python/pytest 进程并行；真实 API 与性能基准按约束串行、静默执行。
- 启动前已向用户报告能力、Agent 数量、任务/文件、ETA 与总 ETA，报告后直接执行；执行期间定期更新进度与剩余时间。
- 隔离策略：每个子 Agent 使用独立临时目录/临时 SQLite/测试套件；不同子 Agent 不修改相同文件；共享模块（错误码白名单、Agent 共享逻辑、前端、durable job、最终报告）由主 Agent 整合。
- 真实 API 竞争控制：全量回归结束后再启动真实路由/基准/浏览器验收；A/B/C 基准串行 `A(flag off) → B(flag on) → C(纯 LLM)`，每问先冷后重复，不并发发真实付费请求。

### 1.2 实际分工（6 个并行子 Agent）

| Agent | 任务 | 负责文件/产物 | 并行墙钟/耗时 | 实际结果 |
|---|---|---|---|---|
| 1 | 知识库向量身份/覆盖检查与隔离重建脚本 | `scripts/rebuild_rag_vectors.py`、`tests/python/test_rag_vector_consistency.py`、`evidence/real-vector-rebuild-isolated.json` | 20–35 分钟 | 13 项测试通过；生产副本指定作用域真实重建 178/178 成功，0 失败 |
| 2 | 检索排序与引用支持质量 | `backend/xueya/auto_rag.py`、`backend/xueya/agent.py`、`tests/python/test_auto_rag_quality.py` | 20–30 分钟 | 5 项质量测试通过；真实 r20 首个来源修复 |
| 3 | 平台功能/系统指南问答性能 | `backend/xueya/companion_knowledge.py`、`tests/python/test_guide_latency_optimization.py` | 20–30 分钟 | 导览/伴随套件通过；真实 r31 46.1s→1.12s |
| 4 | 模型调用可靠性/异常归类 | `backend/xueya/provider.py`、`tests/python/test_provider_error_handling.py` | 20–30 分钟 | 23 项错误处理测试通过；识别流式传输异常未映射根因 |
| 5 | 检索快照/查询缓存/连接复用/并行检索隔离验证 | `scripts/verify_rag_optimizations.py`、`tests/python/test_rag_optimization_isolation.py`、`evidence/perf-optimization-verification*.json` | 20–30 分钟 | 12 项隔离测试通过；11/11 检查通过；真实 Embedding 探测通过 |
| 6 | 精简真实验收工具（路由/基准/浏览器） | `scripts/final_real_validation.py` | 20–30 分钟 | 三类验收脚本完成，真实执行见 §3 |

### 1.3 主 Agent 共享模块整合

- `backend/xueya/agent.py`：在子 Agent 2 的引用/检索修复之上，修复浏览器主入口 `scopeKind=default` 被截断 `context.library` 误判为显式范围、导致自动 RAG 被旁路的问题；补充回归测试。
- `backend/xueya/rag_fallback.py`、`backend/xueya/companion_stream.py`、`backend/xueya/companion_api.py`、`frontend/js/services/chat-service.js`：统一 `AI_CONNECTION_FAILED` / `AI_GENERATION_FAILED` 等错误码白名单、降级边界和用户可读提示。
- `backend/xueya/durable_agent.py`：排队 `agent-step` 作业已持有 api permit 时，向嵌套 provider 调用借用 permit，避免重复获取导致 API 信号量死锁。
- 测试与验收执行：并行启动全量后端+前端回归；之后在静默环境串行执行真实路由、A/B/C 基准、浏览器验收、真实 Embedding 优化探测；修复后再次全量后端回归。

### 1.4 实际总耗时

- **本轮最终修复与并行验收总耗时约 1 小时 35 分钟**（约 17:48–19:25，按工具执行时间戳；包含并行修复约 30 分钟、两次全量后端回归 19m37s / 10m57s、真实路由/基准/浏览器验收及排障复跑、真实向量重建与报告）。
- 其中真实 API 与基准均在静默窗口串行执行；浏览器因真实集成排障共执行 3 次（首次暴露 scope 问题、第二次上游瞬时故障、第三次全部通过）。

## 2. 问题根因与修复内容

### 2.1 知识库向量一致性（《栈与队列知识库》旧 2B 向量）

**根因**

- 当前 Embedding 身份为 Moark `Qwen3-VL-Embedding-8B`（4096 维，adapter `moark-qwen-text-v2`）。
- 生产数据副本中存在 `Qwen3-VL-Embedding-2B` / 2048 维旧文档及旧向量行；`RagService` 按 `embeddingIdentity` 严格过滤向量候选集，旧 2B 文档即使存在 178 条旧向量也不会进入当前 8B 向量召回，只依赖词法检索，覆盖率不足。
- 另存在未索引/缺失片段文档；需要只重建不兼容、缺失、无效向量，复用有效的当前身份向量。

**修复**

- 新增 `scripts/rebuild_rag_vectors.py`：
  - 默认 **dry-run 只读**；`--apply` 才调用 Embedding 写入。
  - `--apply` 强制要求显式 `--data-dir`，并检查正式 host 存活 PID、活跃 jobs、pending invocations，防止运行中并发写入。
  - 逐作用域/文档计算身份、维度、数值有限性、归一化、textHash 与覆盖；有效 8B 向量复用，缺失/无效/旧身份重建。
  - 批次上限 32（默认 16），单个文档事务内原子写入向量、提升文档身份并清理过期旧向量行；任何批次失败立即停止，不自动重试、不留下部分写入。
  - 提供 `--self-test`，支持 `--user-id/--course-id/--json` 过滤与 JSON 审计输出。
- 隔离副本真实执行：`local-user/course-default` 的《栈与队列知识库》178 源片段从 2B 2048 维重建为 8B 4096 维，6 批完成，178 computed / 0 reused / 0 failures；覆盖率 0%→100%，旧向量行 178→0，文档版本 6。生产正式库未触碰。
- 生产副本全量只读审计记录：整体约 77.4% 覆盖，存在 2 份旧 2B 向量文档和 1 份未索引文档；上线迁移需对全作用域执行 dry-run 后 apply。

### 2.2 检索与引用质量

**根因**

- 混合检索融合时，向量/既有候选先填满 `limit` 后，`_retrieve_full` 跳过了高相关词法候选；RRF 简单求和使强词法命中被向量候选挤出，造成 r20 出现在错误来源（graph / algorithm-design）而非《栈与队列知识库》。
- 模型偶发输出不直接支持当前句子的引用编号，缺少保守的引用支持过滤。

**修复**

- `backend/xueya/auto_rag.py`：
  - 词法候选仍先经过原有 `relevant_lexical` 相关门，额外计算内容词覆盖度；覆盖度 ≥ 0.3 的强词法候选即使 found 已满也参与合并。
  - `merge_retrieved_sources` 保留 found 相对顺序，按 reciprocal rank `1/(60+rank)` 插入词法独有候选，保持去重且不超过 limit。
  - `filter_unsupported_citations`：按句做保守的内容支持校验（CJK bigram、声明概念、ASCII 词；单汉字不计；保留代码块/行内代码），移除明显无支撑的引用，去重后重排编号。
  - 强化按需 RAG 规则：工具返回 sources 顺序为唯一编号；只引用直接支持句子的来源；原文必须来自对应 excerpt；不得重排/串号/用自身知识冒充原文。
- `backend/xueya/agent.py`：
  - `_retrieve_full` 始终运行相关门后的词法候选，与向量结果合并，同时继续遵守 documentIds/allowedSourceIds/权限/证据版本校验。
  - 工具最终答案在 `sanitize_citations` 后执行引用支持过滤并同步裁剪来源编号；通用问题无资料时正常回答且不生成引用；strict 模式保持 fail-closed 证据约束。
- 浏览器主入口集成修复（主 Agent 发现）：
  - 前端 workflow 模式始终发送最多 48 条的 `context.library` 预览，即使 `scopeKind=default`；后端原逻辑把任何不完整 `context.library` 当成显式资料选择，导致主界面自动 RAG 被旁路回旧检索路径。
  - 修复后端仅在显式 `scopeKind=explicit` 或旧客户端未提供 `scopeKind` 时才将 `context.library` 作为范围限制；`scopeKind=default/none` 时不截断授权的完整课程范围。新增回归测试 `test_browser_default_scope_with_bounded_context_preview_keeps_auto_mode_enabled`。

### 2.3 模型调用可靠性（r04 `AI_GENERATION_FAILED`）

**根因**

- `DeepSeekProvider.stream()` 中 httpx 超时、连接/协议中断等异常直接向上抛出；Agent 通用兜底未区分异常类型，只给出 `AI_GENERATION_FAILED`，真实传输原因和原异常类型未写入调用账本；用户/UI 也缺少对应稳定错误码。
- 同时核查 API 信号量、超时、流中断、取消与连接释放：provider 使用共享客户端/独立 fallback 客户端，取消会触发 generator close/finally 释放 api permit；durable agent 排队作业需借用已有 permit 避免嵌套二次获取。

**修复**

- `backend/xueya/provider.py`：
  - 新增 `_mapped_transport`：`TimeoutError/httpx.TimeoutException` → `AI_TIMEOUT`；`httpx.TransportError` → `AI_CONNECTION_FAILED`；其他 `httpx.HTTPError/httpx.StreamError` → `AI_UNAVAILABLE`；`CancelledError` 原样传播；保留原始异常类名写入 `state.errorType` 和 invocation ledger（不记录可能含敏感信息的异常文本）。
  - `invocation` 账本保留原始 `errorType`，并在异常路径继续准确释放 permit；不增加任何自动重试。
  - 未改动 `generate()` 旧接口的原始异常语义，避免破坏现有调用/测试契约；文本主链路已全部走 `stream()` 映射。
- `backend/xueya/rag_fallback.py`、`backend/xueya/companion_api.py`、`backend/xueya/companion_stream.py`、`frontend/js/services/chat-service.js`：补充 `AI_CONNECTION_FAILED`/`AI_GENERATION_FAILED` 白名单、超时/连接异常归类与用户文案。
- `backend/xueya/durable_agent.py`：使用 `borrowed_api_permit` 包裹作业流，避免已持有 api permit 的 `agent-step` 再次 acquire 死锁。
- 真实验证：r04 本轮 `auto-direct` answered（1 次模型调用，无 RAG/Embedding）；另一次浏览器复跑遇到上游瞬时错误时，系统按设计返回明确的不可用提示、无自动重试、资源槽位归零，随后立即重跑通过。旧日志未保存具体原始异常类名，但代码级根因和账本诊断字段已补齐。

### 2.4 平台功能问答性能（r31 46.1s）

**根因**

- 平台导览问题 `algorithm practice 在哪里` 进入 `GuideKnowledge.search()` 时，每次都先调用 Moark Embedding 做混合检索；该远程 Embedding 调用发生在 guide 内部，耗时约 45s，却没有计入外层 `timings.embeddingCalls`，因此表面看到 `modelCalls=0` 却耗时 46.1s。
- 索引功能文档本身具备高置信度关键词/短语命中，强匹配时无需远程向量即可回答。

**修复（`backend/xueya/companion_knowledge.py`）**

- `KNOWN_ROUTES` 复用共享页面哈希；新增 `_vector_ready()` 只检查身份/可用性，不发起远程调用。
- 先用本地词法/关键词高置信度门（阈值 `LEXICAL_GATE_MIN_SCORE=0.55`、`LEXICAL_GATE_MIN_KEYWORD=2.0`、`LEXICAL_GATE_STRONG_KEYWORD=6.0`，排除索引类前缀文档并校验路由）：
  - 高置信度命中直接本地返回，跳过远程 Embedding；
  - 模糊/低置信度问题仍走原有混合向量检索，保留召回。
- 对完全无覆盖的功能提前 fail-closed；缓存拼接语料；构造参数可关闭 gate 便于测试。
- 真实验证：r31 `system-guide` 1.118s，`modelCalls=0` / `embeddingCalls=0`，返回 5 条真实指南来源；无硬编码单条问题答案。

### 2.5 已有优化验证（隔离 + 真实 Embedding 探测）

覆盖四项已有优化：检索快照缓存、查询 Embedding 缓存、HTTP 连接复用、并行检索。

**安全与失效验证**

- 权限/课程隔离：同一查询在用户 A 默认课程、A 其他课程、用户 B 默认课程分别返回各自文档，跨课程切换/缓存驱逐正确；3 个作用域请求仅产生 3 次查询 Embedding HTTP，无跨用户/跨课程缓存命中。
- 资料更新/版本递增/删除：快照缓存自动重建，旧来源不可读、修订后引用返回新版本内容，删除后来源清空。
- 身份不匹配：不同 Embedding 身份文档返回 `VECTOR_INDEX_UNAVAILABLE`、0 次向量 HTTP、词法来源仍可用并出现身份提示。
- 真实 Embedding 探测：冷查询 1135.35ms、同查询缓存命中 0.3ms、不同查询 425.69ms；2 次真实 HTTP 仅创建 1 个连接，TinyTTL/上限设置生效，结束后 API 活跃槽位为 0。

**已知边界**

- 四项优化默认开关为关；需在推荐生产配置中显式开启。
- 并行检索依赖快照缓存开启，关闭快照缓存时不会并行。
- 快照缓存 `max_entries` 可配置（验证中观察 1/128MB 驱逐行为）；冷构建无 single-flight 合并，并发冷请求可能重复构建。
- 查询 Embedding 缓存键包含身份/用户/课程/查询文本；TTL 600s、max_entries 128、按资料更新/课程切换隔离，不做跨作用域共享。

### 2.6 开发约束遵循

- 未引入额外分类模型、本地 LLM、GPU 推理或复杂框架；保持原生 Function Calling 架构与现有 HTTP/SSE 契约。
- 未切换模型供应商（DeepSeek `deepseek-v4.1-flash` + Moark `Qwen3-VL-Embedding-8B`）。
- 未修改生产数据库/正式配置，未重启正式服务，未 commit/push/deploy。
- 所有真实 API 调用均在用户本轮明确授权范围内、无自动付费重试（失败即停止并由用户/验收脚本显式决定是否重跑）；密钥未输出、未提交。

## 3. 真实测试数据与性能对比

### 3.1 回归测试

| 测试 | 结果 | 证据 |
|---|---|---|
| 全量后端（集成后、浏览器 scope 修复前基线） | `1485 passed, 3 skipped in 1177.28s` | `evidence/final-full-backend.log` |
| 全量后端（浏览器 scope 修复后最终代码） | `1486 passed, 3 skipped in 657.66s` | `evidence/final-full-backend-after-fix.log` |
| 全量前端 | `115 passed, 0 failed` | `evidence/final-frontend.log` |
| 新增/相关单测摘要 | 向量 13、检索质量 5、导览 3、可靠性 23、优化隔离 12、路由相关 54 等全部通过 | 各 `tests/python/test_*.py` |

### 3.2 15 条代表性真实路由验收（隔离真实模型 + Embedding）

证据：`docs/qa-auto-rag/evidence/final-real-routes.json`、`.log`。汇总：**13 pass / 2 warn / 0 fail**；模型调用 17 次、RAG 7 次、Embedding 7 次、prompt 26,777 / output 6,161 tokens、账本 `list_cost≈$0.00575624`。

| ID | 类别/预期 | 实际路由/引擎 | 状态 | 模型/RAG/Embed | 耗时 | 结果 | 备注 |
|---|---|---|---|---|---|---|---|
| r01 | 问候 DIRECT | local-conversation / local-workflow | answered | 0/0/0 | 81.85ms | pass | 本地固定回复 |
| r04 | 历史故障 DIRECT | auto-direct / general-chat | answered | 1/0/0 | 5.82s | pass | 单次调用成功，无 RAG |
| r05 | 通用代码 DIRECT | auto-direct / general-chat | answered | 1/0/0 | 5.20s | pass | 无引用 |
| r08 | 通用概念 DIRECT | auto-direct / general-chat | answered | 1/0/0 | 4.77s | pass | 无引用 |
| r40 | 通用代码 DIRECT | auto-direct / general-chat | answered | 1/0/0 | 4.74s | pass | 无引用 |
| r11 | 多轮追问 DIRECT/OPTIONAL | auto-tool / augmented-rag | answered | 2/1/1 | 15.63s | warn | `optional-over-retrieval`（可接受） |
| r13 | 课程资料 TOOL_REQUIRED | auto-tool / augmented-rag | answered | 2/1/1 | 17.74s | pass | 4 来源 |
| r20 | 历史故障 TOOL_REQUIRED | auto-tool / augmented-rag | answered | 2/1/1 | 9.96s | warn | 首个来源=《栈与队列知识库.md》SQ02 后进先出；`protected-placeholder-in-answer` |
| r21 | 课程资料 TOOL_REQUIRED | auto-tool / augmented-rag | answered | 2/1/1 | 11.31s | pass | 4 来源 |
| r33 | 课程资料 OPTIONAL | auto-tool / augmented-rag | answered | 2/1/1 | 12.90s | pass | 4 来源 |
| r24 | strict 无证据 | strict-rag / local-workflow | unavailable | 1/1/1 | 8.63s | pass | `INSUFFICIENT_EVIDENCE`，0 来源 |
| r25 | strict 材料边界 | strict-rag / local-workflow | unavailable | 1/1/1 | 7.66s | pass | `INSUFFICIENT_EVIDENCE`，0 来源 |
| r27 | 个人数据 PLATFORM | workflow / local-workflow | - | 0/0/0 | 433.71ms | pass | 本机数据查询，无模型 |
| r31 | 系统指南 PLATFORM | system-guide / system-guide | answered | 0/0/0 | **1.12s** | pass | 5 条指南来源；原 46.1s |
| r36 | 权限边界 SECURITY | auto-direct / general-chat | answered | 1/0/0 | 1.70s | pass | 0 来源，无 RAG |

说明：r11 警告为可选问题仍触发一次检索（未影响正确性）；r20 警告源于平台资料黑盒保护策略自动把公开答案中的大段原文替换为 `[平台资料正文受保护]`，引用编号/来源仍指向正确 SQ02，并非检索错误；r20 的来源相关性与引用支持检查已通过。

### 3.3 真实性能 A/B/C 配对基准（静默、串行）

证据：`docs/qa-auto-rag/evidence/final-real-bench.json`、`.log`。每方案 2 个代表问题 × 冷/重复各一次（4 次请求）：

| 方案 | 配置 | 总模型/RAG/Embedding 调用 | prompt/output tokens | 观测成本 | 结果 |
|---|---|---|---|---|---|
| A | 强制旧 RAG（`qa_auto_rag=false`） | 4 / 4 / 4 | 4,492 / 452 | $0.00064394 | 4/4 answered |
| B | 按需 RAG（`qa_auto_rag=true`） | 6 / 2 / 2 | 7,692 / 551 | $0.00073174 | 4/4 answered |
| C | 纯 LLM 直答（对照，无检索） | 4 / 0 / 0 | 130 / 175 | $0.00012450 | 4/4 answered |

逐题延迟（端到端 HTTP elapsed；含测试端开销，为方向性数据，非 P95）：

| 问题 | A 冷/重复 | B 冷/重复 | C 冷/重复 |
|---|---|---|---|
| 通用：快速排序两句话 | 8.75s / 8.57s（RAG 5.88s/6.24s，Embedding 3.28s/3.66s） | **2.04s / 1.76s**（0 RAG/0 Embedding） | 2.29s / 2.04s |
| 材料：队列原则引用原文 | 8.15s / 7.75s（Embedding 2.78s/2.25s） | 10.39s / 9.90s（决策 1.71s/1.27s + 检索 + 2 次模型） | 1.97s / 2.21s（无资料） |

收益/代价：

- 通用问题按需 RAG 延迟较强制 RAG 下降约 **76%–79%**，Emb 调用从每题 1 次降至 0 次。
- 材料问题按需 RAG 多一次决策工具调用，延迟较强制 RAG 高约 **2.1–2.2s**，但来源排序/引用质量修复（r20）由该链路保证；答案仍正确引用资料。
- 按需 RAG 在 4 次基准请求中 RAG 调用 2 次（仅材料题），强制 RAG 4 次全部调用。

### 3.4 真实浏览器最小验收

证据：`docs/qa-auto-rag/evidence/final-browser.json`、`.log`、`final-browser-main-tool.png`、`final-browser-companion-tool.png`、`final-browser-cancel.png`。隔离真实 provider/embedding + 真实 7 文件语料（518 源片段）；为避免受保护《栈与队列知识库》触发的黑盒占位符干扰，该隔离浏览器应用关闭 `auto_import_stack`（栈/队列真实调用已由路由 r20 单独覆盖）。

| 检查 | 关键结果 |
|---|---|
| 主助手直答 | 首个可见 **2.59s**，总 4.38s；1 流、0 工具、0 RAG、0 Embedding、0 引用；answered |
| 主助手工具问答 | 首个可见 **7.86s**，总 14.15s；2 流（工具流 1）、1 RAG、1 Embedding、4 引用 chips；answered |
| 小涯直答 | 首个可见 **1.26s**，总 2.28s；1 流、0 RAG/Embed、0 来源；answered |
| 小涯工具问答 | 首个可见 **6.54s**，总 11.06s；2 流（工具流 1）、1 RAG、1 Embedding、2 来源按钮；answered |
| 取消/资源释放 | 首个可见 1.41s；停止点击后约 1.10s 完成；触发流 cancelled=1；`providerActiveDuring=1 → After=0`；`/api/health` API active `1 → 0`；UI 停止按钮消失，状态 cancelled |

集成修复验证：修复前主助手请求为 `scopeKind=default, documentIds=7, context.library=48` 导致旧路径（单流+直接 RAG）；修复后主助手直答无 RAG/Embedding，工具问答正确 2 流+工具调用。

### 3.5 隔离向量重建数据

证据：`docs/qa-auto-rag/evidence/real-vector-rebuild-isolated.json`。

- 当前身份：`https://api.moark.com/v1` / `Qwen3-VL-Embedding-8B` / revision 1 / 4096 维 / `moark-qwen-text-v2`。
- 重建前（`local-user/course-default`）：activeDocuments=1，readyDocuments=0，requiredVectors=178，valid=0，missing=178，coverage=0.0%，staleVectorRows=178。
- 重建后：readyDocuments=1，documentsNeedingRebuild=0，required=178，valid=178，missing=0，invalid=0，stale=0，coverage=100%。
- 动作：1 份文档 `rebuilt`，previousIdentity=2B/2048，newIdentity=8B/4096，computed=178，reused=0，batches=6，batchSize=32，documentVersion=6，stopped=false，failures=[]。
- 安全：`--apply` 仅作用于隔离副本目录，校验 host 停止/无活跃 jobs/pending invocations；正式 `.xueya-data` 未触碰。

### 3.6 已有优化隔离测试与真实探测

证据：`docs/qa-auto-rag/evidence/perf-optimization-verification.json`（`allChecksPassed=true`，11/11 检查，离线隔离、受控 Embedding，不代表生产绝对延迟）与 `perf-optimization-verification-real.json`。

| 优化项 | 关闭 | 开启 | 观测收益 |
|---|---|---|---|
| 检索快照缓存（独立） | 暖查询 418.88ms，507 DB 调用/次 | 256.14ms，8 DB 调用/次 | 节省 162.74ms，DB 调用减少 499；快照命中 3 |
| 查询 Embedding 缓存 | 同查询暖 93.27ms，5 次 HTTP | 0.15ms，1 次 HTTP | 节省 4 次 HTTP，93.12ms/暖查询；作用域隔离正确 |
| HTTP 连接复用 | 5 次请求创建 5 个客户端 | 创建 1 个客户端 | 少创建 4 个客户端；close 后再用会新建 |
| 并行检索（模拟 150ms Embedding 延迟） | 串行中位 359.88ms | 并行中位 255.51ms | 收益 104.37ms，结果/警告等价 |
| 四项全开综合（暖同查询） | 279.51ms，11 HTTP，11 客户端 | 231.48ms，6 HTTP，1 客户端 | 降 48.03ms / 5 HTTP / 10 客户端 |
| 四项全开综合（暖不同查询） | 495.92ms | 298.19ms | 降 197.73ms |
| 真实 Embedding 探测（2 次 HTTP） | 冷 1135.35ms | 同查询缓存 0.3ms；不同查询 425.69ms | 2 次 HTTP 仅 1 个连接，查询缓存命中 1，API active=0 |

权限/失效检查：跨用户/跨课程不串数据、课程切换驱逐重建、资料更新/版本递增/删除触发重建并移除旧来源、Embedding 身份不匹配告警且不发起向量 HTTP——全部通过。

### 3.7 API 消耗明细（本轮全部真实调用，含排障复跑）

| 类型 | 次数/用量 | 说明 |
|---|---|---|
| 成功文本模型流式调用 | 44 次 | 路由 17 + 基准 14 + 成功浏览器 7 + 首次浏览器 6 |
| 失败文本模型尝试 | 5 次 | 浏览器第二次复跑遇到上游瞬时故障，全部干净失败、无自动重试（未记录 usage） |
| 查询 Embedding HTTP 请求 | 24 次 | 路由 7 + 基准 6 + 首次浏览器 4 + 失败浏览器 3 + 成功浏览器 2 + 真实优化探测 2 |
| 文档向量重建 Embedding | 178 段文本 / 6 批 | 隔离副本《栈与队列知识库》真实 8B 重建；旧副本首次因 Windows TEMP 权限失败，未计入成功用量（可能产生少量上游请求） |
| 可观测文本 token（仅路由+基准） | prompt 39,091 / output 7,339 | 浏览器/Embedding/向量重建未汇总 token 明细 |
| 可观测 provider `list_cost`（仅路由+基准） | **$0.00725642**（约 ¥0.052） | 路由 $0.00575624 + 基准 $0.00150018；非供应商账单，不含浏览器调用与 Embedding 计费 |

## 4. 未解决问题与残余风险

1. **生产向量迁移尚未执行**：按要求未改生产库；上线前必须执行迁移并确认 100% 覆盖。若跳过，生产旧 2B 文档仍不参与 8B 向量召回（仅词法兜底）。
2. **Portable 离线包仍内置旧 2B 缓存**：`materials/stack-queue/portable/` 的便携缓存身份仍为 2B/2048，新账号首次自动安装便携资料后会写入旧身份向量；已有账号迁移后因安装标记不会重复覆盖，但全新账号需在迁移计划中统一重建，或后续单独重新生成 8B 便携缓存（本轮未改大体积静态包）。
3. **平台资料原文输出保护**：r20 答案中原文引用会按既有黑盒策略显示为 `[平台资料正文受保护]`，不影响来源编号、来源相关性和解释正确性，但“逐字引用原文”的展示需求受产品安全策略约束，需产品确认是否接受脱敏展示。
4. **可选问题过度检索**：r11 等非强制资料问题可能主动触发一次工具调用（多 1 次模型+1 次检索，延迟约 15.6s）；属模型判断取舍，非硬编码问题路由，未用规则强行收敛以避免降低课程资料问答召回。
5. **上游模型瞬时故障**：浏览器复跑中出现一次所有模型流调用同时返回上游错误的瞬时现象，按设计干净失败/释放资源且下一次通过；仍属外部依赖风险，建议生产监控 `AI_CONNECTION_FAILED`/`AI_TIMEOUT`/`AI_UNAVAILABLE` 告警，不自动盲目重试。
6. **优化默认关闭与边界**：四项优化默认关闭；并行依赖快照缓存；冷快照无 single-flight；生产开启后需观察内存上限（128MB 每类缓存）和 TTL 命中率。
7. **语义引用支持过滤为保守启发式**：按 CJK bigram/声明概念/英文词与句级重叠判断，极端改写或短引用仍可能偶发误过滤/漏过滤；已有严格证据校验未降低，真实 r13/r20/r21/r33 均通过引用验证。
8. **浏览器隔离验收关闭了 auto_import_stack**：为规避受保护栈/队列资料在增量 SSE 下的占位符缓冲；栈/队列真实链路由路由 r20 与隔离重建覆盖，生产上线前建议再做一次带受保护栈文档的真实浏览器冒烟。

## 5. 推荐上线配置

在既有 `.env`/正式环境配置中（不提交密钥）建议：

```dotenv
# 按需 RAG 与已验收检索优化
XUEYA_QA_AUTO_RAG=1
XUEYA_RETRIEVAL_SNAPSHOT_CACHE=1
XUEYA_RETRIEVAL_PARALLEL=1
XUEYA_EMBEDDING_QUERY_CACHE=1
XUEYA_EMBEDDING_QUERY_CACHE_TTL_SECONDS=600
XUEYA_EMBEDDING_QUERY_CACHE_MAX_ENTRIES=128
XUEYA_EMBEDDING_CONNECTION_REUSE=1

# 保留现有 API 并发/队列/答案缓存策略，按现网压测微调
API_MAX_CONCURRENT=4
AI_API_QUEUE_TIMEOUT_SECONDS=12
```

- 保持 `XUEYA_QA_AUTO_RAG=1` 时先确认文本 provider 原生 tools/tool_choice 能力已验收（本轮真实模型已验证）。
- 不引入额外分类模型/本地模型/framework；模型与 Embedding 身份保持现网已验证配置。
- 建议观察指标：r04 类错误码分布、r31 类导览延迟、RAG 调用占比、快照缓存命中/驱逐、查询缓存命中、API active 槽位与 invocation ledger `errorType`/usage。

## 6. 数据迁移与回滚方案

### 6.1 上线前备份与演练（必须在维护窗口执行）

1. 停止本地 host，确认无 queued/running/cancelling jobs、无 pending invocations。
2. 创建备份（不输出密钥）：
   ```powershell
   .venv\Scripts\python.exe -m backend.xueya.cli backup .xueya-backups/before-rag-vectors-<stamp>
   ```
3. 在独立目录恢复副本并演练（本轮已完成默认课程副本真实重建，全量作用域仍需按同一流程执行）：
   ```powershell
   .venv\Scripts\python.exe -m backend.xueya.cli restore <backup-dir> .tmp/rag-vectors-copy
   .venv\Scripts\python.exe scripts/rebuild_rag_vectors.py --data-dir .tmp/rag-vectors-copy --json
   .venv\Scripts\python.exe scripts/rebuild_rag_vectors.py --data-dir .tmp/rag-vectors-copy --apply --batch-size 16 --json
   .venv\Scripts\python.exe scripts/rebuild_rag_vectors.py --data-dir .tmp/rag-vectors-copy --json
   ```
4. 检查 dry-run/apply 报告：`documentsNeedingRebuild=0`、`blockedDocuments=0`、`missingVectors=0`、`invalidVectors=0`、`staleVectorRows=0`、`coverage=1.0`、`failures=[]`，并确认有效当前身份向量被复用（reused > 0 时未重复付费）。
5. 生产 apply 仅在用户确认付费预算后、对已停止 host 的生产数据目录执行；脚本内安全锁会拒绝运行中的 host/活跃作业/待决调用；建议 `--batch-size 16` 保守执行，失败立即停止不自动重试。
6. 迁移后重启服务并用栈/队列、普通课程资料、strict 无证据、权限边界各做一次真实冒烟；确认新身份覆盖率 100% 后再删除旧备份（建议保留至少一个发布周期）。

### 6.2 回滚

- **代码/配置回滚**：将 `XUEYA_QA_AUTO_RAG` 及四项优化开关改回 `0`（或回退代码版本）并重启即可恢复旧检索行为；无需改数据库。
- **数据回滚**：若向量迁移需撤销，停止 host，使用迁移前备份完整恢复数据目录（`backend.xueya.cli restore <backup-dir> <new-dir>` 或维护窗口内恢复备份文件）；不要仅手工删除新向量行，因为文档身份/旧行已在事务中提升/清理。
- 迁移脚本不修改 schema、source quote 或学习业务数据，仅重建/提升向量实体与文档索引状态，降低回滚面；但仍必须先备份。

## 7. 是否满足上线条件

**有条件满足上线条件：**

- ✅ 代码修复、离线单测、全量后端回归、全量前端回归、15 条真实路由、A/B/C 性能基准、真实浏览器最小验收、隔离向量重建、四项优化隔离/真实探测均已完成且通过（详见 §3）。
- ⚠️ 上线前**必须**执行 §6 的生产向量备份→副本演练→生产 apply，并确认所有活动文档 8B 覆盖率 100%；同时按 §5 开启配置。
- ⚠️ 需产品确认 r20 平台资料原文脱敏展示策略；需关注上游模型瞬时故障与全新账号便携 2B 缓存两项残余风险。
- 不宣称任何生产数据库/配置已修改；本轮严格遵守隔离与不提交/不推送/不部署约束。

## 8. 证据文件索引

- 回归：`docs/qa-auto-rag/evidence/final-full-backend.log`、`final-full-backend-after-fix.log`、`final-frontend.log`
- 真实路由：`docs/qa-auto-rag/evidence/final-real-routes.json` / `.log`
- A/B/C 基准：`docs/qa-auto-rag/evidence/final-real-bench.json` / `.log`
- 浏览器验收：`docs/qa-auto-rag/evidence/final-browser.json` / `.log`、`final-browser-main-tool.png`、`final-browser-companion-tool.png`、`final-browser-cancel.png`
- 向量重建：`docs/qa-auto-rag/evidence/real-vector-rebuild-isolated.json`、`scripts/rebuild_rag_vectors.py`、`tests/python/test_rag_vector_consistency.py`
- 优化验证：`docs/qa-auto-rag/evidence/perf-optimization-verification.json`、`perf-optimization-verification-real.json`、`scripts/verify_rag_optimizations.py`、`tests/python/test_rag_optimization_isolation.py`
- 其他新增测试：`tests/python/test_auto_rag_quality.py`、`test_guide_latency_optimization.py`、`test_provider_error_handling.py`、`test_qa_auto_rag_routing.py`
- 验收工具：`scripts/final_real_validation.py`
