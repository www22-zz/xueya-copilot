# 学涯 Copilot 后端低延迟与安全流式优化报告

日期：2026-12-21  
范围：在隔离环境完成 P0-A（请求前同步）、P0-B（公开知识库原生流式）、P1（已证实本地延迟瓶颈）实施与验收；随后按用户授权完成最终安全边界核对、provider 超时修复后的真实 RAG 复验、正式数据/配置备份、生产部署与真实浏览器验证（最终结果见 §8；部署前历史快照见 §1）。未 commit/push。  
需求变更：执行中收到用户明确指令——**学涯平台公开知识库资料不再需要原文输出保护**，取消由此触发的全局 SSE 缓冲，直接恢复原生流式；账号隔离、私有资料权限、敏感信息保护保留。本报告按新政策交付。

## 1. 部署前工作区与正式站点版本核查（历史快照；最终状态见 §8）

- 分支/HEAD：`codex/fix-learning-load-acceptance` / `e38871d`；工作区保留全部既有未提交修改，未 reset/clean/commit。
- 正式服务：`http://127.0.0.1:4173`，PID `55728`，启动时间 **2026-12-20 21:21:35**，`GET /api/health` 返回 `ok=true`、`engine=deepseek`、`model=deepseek-v4.1-flash`、`uiBuild=2026-12-19-learning-load-2`、`instanceId=f60043c9-0876-4506-8fa1-8671c82e9fdb`。
- **版本差异**：本轮及上一轮后端文件（如 `account_scope.py` 23:34、本轮 `agent.py`/`rag_scope_adapter.py`/`provider.py` 等 00:xx–01:xx）均晚于正式进程启动时间，故**正式后端进程未加载最新代码**；前端静态文件由服务按请求读取，磁盘文件已是最新。本轮按要求不重启正式服务。
- 配置（仅布尔/非密钥摘要）：`.env` 已开启 `XUEYA_QA_AUTO_RAG=1`、检索快照缓存、并行检索、查询 Embedding 缓存（TTL 600 / 128 条）、Embedding 连接复用、`AI_RAG_GENERAL_FALLBACK=1`、`XUEYA_CATALOG_ENABLED=1`；`XUEYA_EVIDENCE_FASTPATH` / `XUEYA_EVIDENCE_VERSION_FASTPATH` 未设置；本轮未新增/修改 `.env` 或生产数据库。
- 部署前精确回滚检查点：修改前关键文件快照 `.tmp/latency-rollback/before/`（1,184 个文件）与当前未提交 diff `.tmp/latency-rollback/baseline-working.patch`；正式健康快照 `.tmp/latency-rollback/health-before.json`。

## 2. 修改文件与实现（区分上一轮成果）

上一轮的 `frontend/js/app.js` 流式权威正文/去重播、`frontend/js/ui/chat-scroll.js` 顶部锚定、小涯原位更新与 `frontend/js/study-companion.js` 修复全部保留；本轮在其基础上做以下增量：

### 2.1 P0-A：请求前同步（新增改动）

- `frontend/js/workspace-controller.js`
  - 重写资料同步为**事件驱动 + 版本化 + single-flight**：
    - 首次/失效后读取轻量 `/api/platform/knowledge/catalog?courseId=...` 元数据签名（`id:version:contentRevision:archived`）；仅签名变化/强制时才 `GET /api/platform/documents` 拉取完整 chunks 并 `applyDocumentList`，不再每次发送全量同步。
    - Scope key 包含 course + data owner + token；课程/账号切换递增 generation、abort 在途请求；旧响应不得覆盖新范围。
    - 并发前台/后台共享同一 flight；上传/编辑/删除/`xueya:materials-changed` 触发失效、取消旧 flight 并做 700ms 合并后台核对；失败会 toast、保持 dirty 并在下次重试。
    - 已确认且签名匹配的 warm 路径对普通发送和 `whenStale` 后台水合跳过重复 catalog；显式后台调用、focus/visibility 仍会校验服务端版本。
  - 新增 `uploadPending` getter，供发送路径判断是否真正依赖资料列表。
- `frontend/js/app.js`
  - `askNow` / `askInline`：**普通/默认范围发送不再等待同步**——立即发起请求（`scopeKind:'default'`、不带 `documentIds`，后端使用当前授权的权威课程范围），同时 `syncInBackground()`（`{background:true, whenStale:true}`）后台水合/校验；显式选择、stored scope、附件或上传处理中仍按依赖等待。
  - 同步失败时已由 controller 提示并保持 dirty；请求不带陈旧默认 `documentIds`，由后端当前授权范围兜底。
- `tests/unit/document-sync.test.js`（新增，8 项）：warm 跳过 catalog/全量、变更/删除修订、并发合并、旧课程响应丢弃、失败恢复、materials-changed 防抖、cold 背景水合、上传修订。
- `scripts/check_document_sync_browser.py`（新增）：mock Chrome 验证 cold/inline/explicit 发送。

### 2.2 P0-B：公开知识库原生流式（按新政策）

- `backend/xueya/account_scope.py`
  - 移除 JSON/SSE 响应体拦截、全局 `has_protected_sources` 丢弃 `content/reasoning/draft` 和 `done` 前合成 content 的逻辑；保留账号 owner 绑定、`X-Xueya-Owner` 旧身份 `409 ACCOUNT_CHANGED`、自动建课。
- `backend/xueya/rag_scope_adapter.py`
  - `public_source_projection` 保留公开/授权来源的 `quote/excerpt` 与必要展示字段（id/title/location/documentId/version/documentRevision/origin 等），剔除内部字段（scopeOrigin/hashes/spans/provider 元数据）；不再标记 `protected`。
  - `public_api_projector` 不再做全文脱敏/片段替换/整答替换（`has_protected_sources=False`），改为统一元数据白名单：来源对象、document/artifact 形状、内部字段（`fileHash/textHash/uploadHash/embeddingIdentity/parserVersion/scopeOrigin` 等）和 job 载荷均做规范化；AI/companion 响应使用 `strict_sources=True`，平台检索/阅读接口保留 UI 所需 score/blockType 但同样不泄露内部哈希/路径。
  - `ScopeAdapter` 的公共/私有库聚合、opaque `pub-...` 别名、来源校验与跨账号隔离逻辑保持不变。
- `backend/xueya/app.py`
  - `/api/agent*`、`/api/ai*` 保留元数据规范化（不再缓冲或删除公开资料正文）；移除 `/api/platform/documents/original` 对公开平台文档的 403（仍按账号 scope 校验）。
  - bootstrap/jobs 列表、job 状态/取消/重试、jobs SSE 事件统一走 `public_job_projection`，去除内部哈希/provider URL 配置；`/entities`、`/learning/workspace` 等输出做同一投影。
- `backend/xueya/rag_http.py`、`backend/xueya/knowledge_base.py`、`backend/xueya/library_http.py`、`backend/xueya/learning_ui_api.py`
  - `/rag/search`、`/knowledge/search` 的来源统一为安全白名单 DTO（含 quote/score/blockType 等 UI 字段）；`/rag/read` 的 `source/parent/original` 仅返回白名单字段，公开与私有授权读取均保留正文，私有授权读取保留纠错所需 span/blockId，但不再返回原文件哈希。
  - `/rag/export`、`library/read`、`learning/workspace` 等文档/产物输出走 document/artifact 投影。
  - `/rag/validate` 兼容投影后的引用：强制校验 `id/documentId/documentRevision/version/quote`；若客户端提供 `fileHash/textHash/page/blockId/start/end` 则逐项与服务器已存来源比对，缺省跨度时要求 quote 与服务端来源全文完全一致；旧原始引用仍按原字段全量核验，伪造字段继续拒绝。
- `backend/xueya/rag_service.py`
  - parse/index 作业 checkpoint 不再写入 `fileHash` 或完整 embedding identity（仅保留 model/revision/dimension/completed），避免通过作业检查点泄露内部 URL/哈希。
- `frontend/js/knowledge-base.js`、`frontend/js/workspace-controller.js`、`frontend/js/ui/workspace-views.js`
  - 移除“平台预置资料正文受保护”的文案/禁读/禁导出逻辑；资料目录显示“查看原文”，来源弹窗展示公开 quote，允许下载原件/导出；保留平台资料的纠错按钮限制。
- 测试更新：`tests/python/test_stream_protection_contract.py`、`test_private_library_boundary.py`、`test_rag_boundary_and_blackbox.py`、`test_cross_course_presets.py`、`test_truthful_catalog.py`；`scripts/check_private_library_browser.py` 期望同步更新。
- **未实现**旧方案中的跨分片流式脱敏/污点追踪/复杂输出保护——新政策下公开资料不需要；账号隔离与私有资料权限仍由 repo/ScopeAdapter 的授权检查保证。旧契约文档（`docs/api-contracts.md:94`、`docs/delivery/FINAL-DELIVERY.md:482/510` 等）仍描述旧保护策略，建议在批准后同步更新。

### 2.3 P1：RAG / 上游 / 超时可靠性优化

- `backend/xueya/agent.py`
  - `_auto_rag_stream` / `policy_stream`：流式 content 校验无条件使用 `EvidenceVersionGuard` 快速路径（不再依赖未开启的 `evidence_version_fastpath` flag）；guard 不匹配时回退全量 `evidence_current`，最终权威 stale 校验仍保留。
  - 新增 `_private_scope_rows` / `_library_from_rows`，`workflow` 一次读取私有 documents/sources 并复用于 `current_library` 与 `_own_course_document_ids`，消除重复全库扫描；保留原有作用域/默认文档 narrowing 语义。
  - 修复 `documentIds` 全量默认范围与旧预览 `context.library` 冲突：当 `default_document_scope=true` 时不再将陈旧预览当作显式缩小（修复既有失败用例 `test_document_scope_searches_beyond_browser_preview_and_first_48_sources`）。
- `backend/xueya/companion_stream.py`
  - companion auto-RAG 第二轮加入同款 `EvidenceVersionGuard` + 全量回退，保留最终 stale 撤回。
- `backend/xueya/corpus_cache.py`
  - `evidence_scope_token` 增加 `SUM(deleted)`，覆盖绕过 `repo.put` 的原始软删除（如 practice cleanup），使 guard 失效检测覆盖更多写路径。
  - **生产验证中发现并修复的 guard 热点**：原 `EvidenceVersionGuard` 每个 content 分片都执行全作用域 `COUNT/SUM/MAX` 扫描；在正式库实测 75–146ms/scope（私有+公共两 scope 约 0.2–0.3s/分片），会拖慢长 RAG 流式。现改为 SQLite O(1) 写标记门控（同连接 `connection.total_changes` + `PRAGMA data_version`，实测约 0.023ms/次）；仅当写标记变化时才重算原作用域 token 并比较，保持 repo/原始 SQL/软删/硬删/课程变更的全部失效语义不变。新增测试 `test_evidence_guard_skips_scope_scan_until_db_changes`。
- `backend/xueya/rag_search.py`
  - 预编译/缓存 ASCII 边界别名正则（`lru_cache`）并先做 `alias in text` 预过滤；不改变 `terms()` 输出语义/顺序。
- `backend/xueya/provider.py`、`backend/xueya/config.py`
  - 修复流式 `asyncio.timeout` 跨 `yield` 泄漏问题：原实现在长回答超过 60s 默认时限时，取消落在 SSE 消费任务/下游 I/O 上，导致流异常终止且无 `done`；改为显式 deadline（每次等待下一行时用 `asyncio.timeout(remaining)`，不在 yield 两侧持有超时上下文），保留 httpx 读超时与取消释放。新增 mock 回归证明超时稳定映射 `AI_TIMEOUT` 且不会取消消费者。
  - 新增独立配置 `AI_STREAM_TIMEOUT_SECONDS`（默认 60，合法范围 5–600，`.env.example` 已补充说明）；根据实测 Q3（约 205s 完成）在正式 `.env` 配置为 **300**，仅影响单次流式生成总时限，取消/httpx 读超时与运行预算仍保留。
- `tests/python/test_p1_latency_optimizations.py`（新增，5 项 + provider timeout 回归）：`terms()` 旧/新精确等价、guard 对 repo/原始 SQL/软删/硬删/修订等失效、预加载行复用、companion stale 撤回、provider 超时不泄漏。
- 未做（保持最小范围）：`_retrieve_full` 的重复 lexical 合并扫描（需更大等价性证明）、多 scope 查询 embedding 复用（涉及缓存键/权限快照）、全量生产遥测字段改造（本轮用隔离 harness 采集；避免扩大改动）。

## 3. 安全契约、等价性与审批状态

- **用户新政策已生效**：已获准公开的学涯平台知识库资料不需要原文输出保护。本轮按新政策从公开资料路径移除了原文投影、全局 SSE 缓冲、公开原件下载限制；不再需要跨分片检测/流式脱敏/污点追踪，也未实现这些机制。
- **保留的安全不变量**：
  - 账号身份、owner scope、私有文档访问仍按 repo/ScopeAdapter 强制执行；两账号隔离测试（私人文档列表/检索/read/original/聊天/模型 payload 不出现另一账号标记）通过。
  - 服务 API key/token 不进入 health/bootstrap/agent 响应；账号 token 不因短数字/标识片段被破坏的既有回归仍通过。
  - `RAG_USE_CASE_FORBIDDEN` 仍禁止旧出题/学习生成路径直接消费平台 RAG（若不在此次公开政策范围内，保留更保守）。
- **审批状态**：公开资料原生流式已按用户明确指令在隔离环境实施并通过；无需新增流式 feature flag。旧报告 §5/§7.1 中“全局保护必须保留”的结论已被本轮用户指令取代，旧文档/报告描述需在部署前更新以免矛盾。
- **最终元数据/私有边界核对（2026-12-21）**：投影器与路由复核后，来源/文档/产物/job 载荷统一白名单；`rag/read` 不再泄露 parent 原文内部字段或 `original.fileHash`；文档/产物不再输出 `fileHash/textHash/uploadHash/embeddingIdentity/parserVersion/scopeOrigin/knowledgeImportSignature` 等内部字段；作业 checkpoint 不再持久化哈希/Provider URL；私有资料仍严格按 owner/scope 隔离，公开资料正文按新政策保留。完整边界与引用校验测试通过（见 §5）。
- **未证明/保留项**：公开资料的输出保护取消后，“任何模型输出全文检查”不再是策略要求；非公开/敏感信息保护依赖鉴权、作用域和上述元数据白名单，未新增绕过。

## 4. 性能基准与前后对比

### 4.1 P0-A 请求前同步

| 场景 | 基线/旧实现 | 本轮 |
|---|---|---|
| Mock Chrome 全量同步基线（8 docs / 800 chunks / 1.31MB `/documents`） | **496.6 / 429.4 ms**（含全量拉取+应用） | — |
| 上一版 catalog 每次校验 | **212.7 / 159.6 / 191.2 ms**（每次 1 catalog） | — |
| 本轮 warm 未变化发送（A 的 mock 测量，3 次） | — | **83.8 / 61.5 / 69.5 ms**；每次 catalog=**0**、`/documents`=**0** |
| 本轮隔离 mock browser harness | — | cold direct `fetchStart=70.4ms`（sync 后台 37.2ms，不阻塞）；warm direct `fetchStart=41.2ms`；catalog 网络调用 `cold=2` / `warm=0` |
| Cold 首问/Inline 首问（`scripts/check_document_sync_browser.py`，catalog/documents 人为各延迟 500ms） | 旧实现会等待全量同步 | Cold **55.9ms**、Inline **3.6ms**（`scopeKind=default`，无 `documentIds`，后台完成水合）；显式选择 **571.7ms**（按要求等待同步） |
| 真实隔离请求 click→请求发起 | 上一轮基线含全量同步约 **5.4–6.56s** | Q1 **301.1ms**、Q2 warm **100.1ms**、Q3 重试 **327.9ms**、小涯 **201.9ms**（真实环境；无全量 `/documents` 阻塞） |

结论：未变化资料的连续发送不再触发全量文档同步；默认问答不再被资料同步阻塞，显式选择/上传依赖仍保留等待与失败提示。

### 4.2 P0-B 公开资料原生流式与安全

- Mock browser harness（真实前端 + mock provider，隔离临时 DB）：
  - `warm_direct_1_cold` first SSE 85.3ms → first content frame 111.1ms → first visible 147.3ms → done 308.4ms。
  - `warm_direct_2` first visible 104.2ms → done 275.9ms。
  - `auto_rag_queue` first visible 171.9ms → done 364.1ms（1 source）。
  - `companion_direct` first visible 58.5ms → done 250.2ms；`companion_rag_queue` 91.2ms → 280.5ms。
  - **`public_platform_rag`**（公开平台资料账号）：first visible 159.5ms → done 347.2ms，`source_ok=true`；native before done 全部 5 路径 `main_direct/main_rag/companion_direct/companion_rag/public_platform_rag` 均为 `true`。
  - `no_replay_after_done=true`，`page_errors_empty=true`，`changed_material_sync_triggered=true`。
- Security harness（6 个用例）：`public_direct_split_boundaries`、`public_direct_long_pattern`、`public_rag_tool_streaming`、`public_companion_direct_streaming`、`public_companion_rag_streaming`、`private_cross_account_isolation` 全部通过；公开资料按政策原生流式，私有跨账号隔离仍阻止泄露。

### 4.3 P1 已证实本地瓶颈

| 项目 | 隔离测量基线 | 本轮处理 |
|---|---|---|
| 每 content chunk 全量证据校验 | `_auto_rag_stream` 每 chunk `evidence_current` 中位 **99.4ms**、96 次 DB 查询；248 个 content 事件可累计约 6–25s 本地阻塞 | 改为 `EvidenceVersionGuard`；正式库实测旧 guard 每次全作用域扫描 **75–146ms/scope**，最终改为 O(1) 写标记门控（**0.023ms/次**），仅在确有写入时重算作用域 token，保留最终全量校验/回退；新增 companion guard |
| `rag_search.terms()` 别名正则重复编译 | 818 条真实 quote 全量 **285.9ms** | 预编译 + 子串预过滤后 **63.4ms（约 4.5×）**；等价性测试对 fixture 与 818 quotes 通过 |
| 每请求重复读取 documents/sources | `current_library` 110–151ms + `_own_course_document_ids` 115–126ms（生产规模副本） | 合并为一次私有 scope 行读取并复用，保留公共库/账号语义 |
| 长流超时误取消（真实 Q3 暴露） | 生成超过 provider 默认 60s 时，`asyncio.timeout` 跨 yield 取消消费者，SSE 无 `done` 异常结束 | 改为显式 deadline 逐行超时；新增 mock 回归，超时稳定抛出 `AI_TIMEOUT`、不取消消费者 |

### 4.4 真实 API 隔离验收（4 条目标问题，隔离副本，未触生产）

说明：四条问题共用同一隔离数据副本、真实 DeepSeek/Moark API、真实浏览器；时间相对浏览器点击；外部 API 波动明显，不能将单次绝对时间当作加速比。Q3 初次两次中断后定位到 provider 超时缺陷并修复；随后补做了真实 Q3 验收（见下方 Q3 说明及 §8）。

| 问题 | 结果 | 核心时间线 | 调用次数 |
|---|---|---|---|
| 1. 什么是冒泡排序？（主助手普通直答） | **成功** | requestStart **301.1ms**；首上游正文 **2.568s**；首下游正文 **2.568s**；浏览器首可见 **2.582s**；done **6.802s**；200 个 content 帧；首可见→最终 4.271s；maxDrop=0；服务端 totalMs 6.497s | 模型 **1** / RAG **0** / Embedding **0** |
| 2. 冒泡排序的时间复杂度是什么？（同会话暖态） | **成功** | requestStart **100.1ms**；首上游正文 **1.543s**；首下游正文 **1.544s**；浏览器首可见 **1.567s**；done **3.043s**；78 个 content 帧；maxDrop=0；totalMs 2.938s | 模型 **1** / RAG **0** / Embedding **0** |
| 3. 根据课程资料解释冒泡排序。（主助手 auto-RAG） | **修复 provider 超时后完成（`AI_STREAM_TIMEOUT_SECONDS=300`，隔离真实 API）** | 首次两次中断后，120s 配置验证优雅收尾：`partial` + `done`（`AI_TIMEOUT`，1487 字，2 来源，130.5s，243 content 帧）；300s 配置复验：requestStart 265.5ms；首上游正文 8.784s；首下游正文 8.939s；浏览器首可见 **8.959s**；done **205.68s**；**`answered`**，1530 字，**1 个引用来源**，257 个 content 帧（maxDrop=6），模型 **2** / RAG **1** / Embedding **1**，无隐藏调用 |
| 4. 小涯：什么是二叉树？（companion） | **首次失败后重试成功** | 首次因 `AI_CONNECTION_FAILED` 34s 无正文；重试：requestStart **201.9ms**；首上游正文 **2.323s**；首下游正文 **2.323s**；答案首可见 **2.332s**；done **4.400s**；95 个 content 帧；回答 584 字 | 模型 **1** / RAG **0** / Embedding **0** |

Q3 说明：
- 初次两次中断定位到 `provider.stream` 超时取消跨 yield 的**本地程序缺陷**；修复后以显式 deadline 映射 `AI_TIMEOUT`，120s 配置返回 `partial` + `done` 而不再异常断流。
- 随后以 300s 独立流式超时完成真实 Q3：正文、引用及 `answered` 完成状态均正常；浏览器首可见 8.959s，流式持续到 205.68s，证明公开资料原生流式与 RAG 链路正常。生产 `.env` 已按该实测配置 `AI_STREAM_TIMEOUT_SECONDS=300`，取消与 httpx 读超时保护保留。
- Q3 证明公开资料已恢复原生流式，RAG/Embedding 各 1 次，无隐藏第三模型调用。

## 5. 测试与验收汇总

- 前端定向（`document-sync`, `workspace-ui`, `qa-frontend`, `chat-scroll`, `chat-ux`, `streaming`, `draft-streaming`, `stream-reveal`, `qa-auto-rag`）：**97 passed / 0 failed**。
- 后端定向：安全/私有边界/公开流式/目录/auto-RAG/companion/P1/chat boundary/provider 等既有回归**全部通过（0 failed，2 skipped）**；本轮最终修复投影与引用校验后复跑核心安全/流式/Agent/MCP/学习集成，累计 **429 passed / 2 skipped**（含重复复跑；`git diff --check` 通过）。
- 新增测试：`test_evidence_guard_skips_scope_scan_until_db_changes`（验证无写入时 20 次 `guard.current()` 不触发作用域扫描，写入后失效并可 refresh）。
- 隔离 mock harness（`scripts/check_backend_latency.py --modes api,security,browser --samples 1`）：`api=true`、`security=true`、`browser=true`；warm sync network calls `cold=2/warm=0`，所有流式路径在 done 前有正文，`no_replay_after_done=true`，无页面错误；P0-A 浏览器检查 cold 55.9ms / inline 3.6ms / explicit 571.7ms。
- 真实 API（隔离副本）：Q1、Q2、Q4（重试）成功；Q3 修复 provider 超时后 120s 优雅 partial/done、300s 成功 `answered`（1530 字、1 引用、205.68s）；无持续无限重试。
- 真实生产验证（备份部署后）：见 §8，主助手直答、生产 RAG 问答、小涯问答及顶部锚定交互全部验证通过。

## 6. 回滚步骤（只回滚本轮，不破坏既有工作区）

1. 本轮修改前精确快照位于 `.tmp/latency-rollback/before/`，并保存 `.tmp/latency-rollback/baseline-working.patch`（含上一轮全部未提交修改作为基线）。
2. 需要回滚本轮时，将以下文件从快照恢复（不要 `git reset --hard`/clean 整个工作区）：
   - 后端：`backend/xueya/{account_scope,rag_scope_adapter,app,rag_http,agent,companion_stream,corpus_cache,rag_search,provider}.py`
   - 前端：`frontend/js/{app,workspace-controller,knowledge-base}.js`、`frontend/js/ui/workspace-views.js`
   - 测试/脚本：`tests/python/test_{stream_protection_contract,private_library_boundary,rag_boundary_and_blackbox,cross_course_presets,truthful_catalog}.py`、`scripts/check_private_library_browser.py`
   - 删除本轮新增：`tests/python/test_p1_latency_optimizations.py`、`tests/unit/document-sync.test.js`、`scripts/check_document_sync_browser.py`、`scripts/check_backend_latency.py`、本报告。
3. 本轮正式部署前已另做完整备份：`.xueya-backups/release-20261221-0225/`（`data/` 42 个文件、SQLite 719,822,848 字节、integrity_check=ok；`config/.env` 为部署前原始配置）。需要回滚生产配置时恢复该 `.env`（移除 `AI_STREAM_TIMEOUT_SECONDS=300`）并重启；生产数据备份用于数据恢复，不与其他备份互相覆盖。
4. 上一轮备份 `.xueya-backups/release-20261220-1941/` 保持未动；本轮未执行 commit/push。

## 7. 正式部署状态与剩余风险

**正式部署已完成（2026-12-21，按用户授权）**
- 备份：`.xueya-backups/release-20261221-0225/`（数据 + 原始 `.env`，完整性校验通过）。
- 配置：生产 `.env` 新增 `AI_STREAM_TIMEOUT_SECONDS=300`（独立流式生成总时限；代码默认 60，合法范围 5–600；取消/读超时保留）。
- 服务：最终运行 PID `21164`（父进程 `52964`），启动于 **2026-12-21 02:45:00 +08:00**，`GET /api/health` 返回 `ok=true`、`instanceId=70fe814e-db5f-4c7e-9fe2-917c76df4bb8`、活动资源 `cpu=0/api=0`；最新源码 mtime `2026-12-21 02:43:28`（`corpus_cache.py`）早于进程启动，确认已加载最新代码；服务错误日志为空。
- 备份后未做需要迁移的数据库操作；Bootstrap/health/生产浏览器验证均使用只读路由保护（阻断平台写入与付费建议）。

**剩余风险**
- 外部 DeepSeek/Moark API 延迟与断连仍有波动：生产验证期间出现过 `RemoteProtocolError` / `AI_CONNECTION_FAILED`（长 RAG 调试期间叠加了旧 guard 热点，已修复）；应用按设计输出 partial 或 unavailable + done，不自动无限重试。生产 RAG 成功请求 28.6s、小涯成功请求 34.6s，表明上游仍可能较慢。
- `_retrieve_full` 仍有补充 lexical 合并扫描；多 scope 查询 embedding 仍有重复（账号+公共库场景），需独立等价性/权限验证后再优化。
- P0-A warm 路径依赖 focus/visibility 与变更事件触发后台校验；跨标签页服务端变更最坏延迟到下一次聚焦/变更，不会越权（服务端仍权威校验）。
- 旧平台文档原件可下载/导出是新政策的直接结果；如仍需“可公开正文但限制原件下载”需另行明确策略。
- 旧契约文档中部分历史章节仍描述公开资料原文保护；其结论已被用户 2026-12-21 新政策及本报告取代，后续文档整理时再同步，避免误读。
- 未 commit/push；工作区保留全部既有及本轮未提交修改。

## 8. 最终核对、真实 RAG 复验与生产部署验证（2026-12-21）

### 8.1 私有资料、敏感字段与内部元数据边界

- 复核并修正投影器/路由后，`/api/platform/knowledge/search`、`/rag/search`、`/entities?kind=source` 等来源 DTO 统一为白名单字段；`/rag/read` 的 parent/original 仅保留安全字段，公开别名和私有授权读取按账号 scope 校验；`/rag/export`、`/library/read`、`/learning/workspace` 的文档/产物执行 document/artifact 投影；jobs/bootstrap/status/events 执行 job 投影；`rag_service` checkpoint 不再持久化 `fileHash`/Provider URL；AI/companion 输出使用 `strict_sources=True`。
- `/rag/validate` 保持旧引用核验语义并兼容投影引用：必须匹配来源 id、documentId/documentRevision/version 与 quote；客户端若携带 fileHash/textHash/page/blockId/start/end 则逐项严格比对（伪造字段继续拒绝），服务端解析隐藏哈希/跨度，不降低安全性。
- 相关边界、私有跨账号隔离、公开原生流式、auto-RAG/companion、Agent/chat 边界、RAG 缓存/guard、MCP/学习集成回归全部通过；无全量审计扩大范围。

### 8.2 Provider 超时修复后的真实 RAG 验收

- 120s 配置：Q3 返回 `partial` + `done`（`AI_TIMEOUT`），1487 字、2 引用、130.46s；证明超时不再误取消 SSE 消费者。
- 300s 配置：Q3 返回 `answered`，1530 字、1 引用、首可见 8.959s、done 205.68s、257 content 帧、模型 2 次/RAG 1 次/Embedding 1 次，正文、引用、完成状态正常。
- 依据该实测将正式配置设为独立 `AI_STREAM_TIMEOUT_SECONDS=300`；未改变其他生成/读超时和取消机制。

### 8.3 正式服务备份、部署与加载确认

- 部署前健康：`ok=true`、活动 `cpu/api=0`、无活动 jobs，旧 PID `55728`、旧 instanceId `f60043c9-0876-4506-8fa1-8671c82e9fdb` 已于 2026-12-20 21:21 启动。
- 安全停服后完整备份至 `.xueya-backups/release-20261221-0225/`：CLI 备份 42 个文件（SQLite 719,822,848 字节 + 原件 + manifest），`PRAGMA integrity_check=ok`；`.env` 原始配置复制到 `config/.env`（修改前不含新超时项）。
- 写入 `.env` `AI_STREAM_TIMEOUT_SECONDS=300` 后重启；因生产验证发现并修复 `EvidenceVersionGuard` 全作用域扫描热点，二次安全重启加载最终代码。
- 最终运行状态：PID `21164`（父进程 `52964`），启动 `2026-12-21 02:45:00 +08:00`，`instanceId=70fe814e-db5f-4c7e-9fe2-917c76df4bb8`，`/api/health` `ok=true`、`uiBuild=2026-12-19-learning-load-2`、`active={cpu:0,api:0}`；最新修改源文件 `backend/xueya/corpus_cache.py` mtime `02:43:28` 早于启动时间，确认新进程已加载最新后端代码；`.tmp/xueya-service.err.log` 为 0 字节。

### 8.4 生产真实浏览器验证（只读路由保护）

- **主助手普通问答**（`main_direct`）：`answered`；首可见 **2.43s**、done **3.46s**、正文 72 字、0 引用；原生流式首字在 pending 期间出现。
- **生产 RAG 问答**（`main_material`，修复 guard 后）：`answered`；首可见 **11.55s**、done **29.18s**、正文 662 字、**4 条引用**且来源为哈希知识库；页面无错误、无生产写入。此前修复前的长 RAG 尝试（`main_stack_queue`）因 guard 慢查询叠加上游 `RemoteProtocolError` 在 240s 仅 partial，随后按诊断修复并验证。
- **小涯问答**（`companion_direct`）：首次/重试受上游波动影响 `AI_CONNECTION_FAILED`；修复 guard 后重试成功：`answered`、`general-chat`、103 字、0 来源、done **34.6s**（首可见 34.2s，提示 `first_visible_after_pending`，属上游慢响应；无页面错误）。
- **顶部锚定交互**（生产真实浏览器，`#chatThread`）：回答流式期间锚定成功，`answerTop=12px`、`scrollTop=118`，流式输出期间 `scrollTop/answerTop` drift=0，`maxDistanceFromBottom` 194px（未跟底）；真实滚轮接管 `118→0`，随后 428 个流式采样中 `scrollTop` 始终为 0；完成后“↓ 回到最新”点击到达底部 `894/894` 且按钮隐藏；外层 `window.scrollY=0`；回答 `answered`（1134 字、29.5s）。全部检查 `ok=true`。
- 证据：`docs/qa-auto-rag/evidence/production-release-20261221-deploy-summary.json`、`production-release-20261221-top-anchor-raw.json`；原始 smoke/隔离结果位于 `.tmp/production-smoke*.json` 与 `.tmp/backend_latency_real_rag_*.out`（含公开资料正文的原始文件仅保留本机 `.tmp`，摘要证据不含答案正文/密钥）。
