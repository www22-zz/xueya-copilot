# 按需 RAG 工具调用：阶段 0 基线核查（BASELINE）

日期：2026-12-20
范围：只读核查 + 既有测试基线；未修改 Git 工作区、未调用真实付费 API、未改生产配置/数据库、未 commit/push。

## 1. 工作区与 DSH 交接状态

- 当前分支：`codex/fix-learning-load-acceptance`（按要求未切换分支）
- HEAD：`e38871dc5009e6e579c282c957f9165ac3801540`
- 未提交改动：179 个已跟踪文件被修改/删除 + 80 个未跟踪路径（含 DSH 新增报告与代码），`git status --short` 共 208 条路径。
- 关键未跟踪实现文件均在本地：
  - `backend/xueya/qa_policy.py`（共享问答策略、prompt、引用清洗、thinking 选项）
  - `backend/xueya/corpus_cache.py`、`backend/xueya/embedding_cache.py`（快照/查询缓存）
  - `backend/xueya/companion_stream.py`（小涯 SSE）
  - `backend/providers/deepseek.py`、`frontend/js/services/browser-cache.js`
  - `tests/python/test_qa_refactor_acceptance.py`、`tests/python/test_performance_optimization.py` 等
  - `reliability/`、`performance-optimization/` 报告与证据
- DSH 修复核对结果：
  - **已存在** 检索相关性 gate：`backend/xueya/rag_search.py` 的 `content_query_terms` / `relevant_lexical`；`backend/xueya/rag_service.py:481` `_filter_relevant`；`backend/xueya/agent.py` `_lexical_relevant` 与 `_retrieve_full`。
  - **已存在** 无证据默认增强走一次通用回答、严格模式 fail-closed：`backend/xueya/agent.py:946` `policy_stream` 与 `:1373` `_strict_stream`、`backend/xueya/rag_fallback.py`。
  - **已存在** 前端无正文失败不展示未核实 sources：`frontend/js/services/chat-service.js` 的 `streamFailure`（约 :235-245）。
  - **已存在** 模型/流式失败原因写入 timings：`backend/xueya/qa_latency.py` `ResponseTiming.failure`、`agent.py` `finish()` 与 workflow finally。
  - **发现与 DSH 可靠性报告不一致的一处**：报告第 4.3 节称 `ResponseTiming.snapshot` 增加了 `activeStage`，但当前 `backend/xueya/qa_latency.py:83-95` 的 `snapshot()` **没有输出 `activeStage`**；`agent.py:489` 读取 `timing_snapshot.get("activeStage")` 实际得到 `None`。本轮在遥测扩展时补齐（不改变旧断言，`test_p0_model_failure_persists_reason_and_stage` 仅允许 `generate` 或 `None`）。
- 未发现 DSH 报告提到的未提交修复缺失，也没有迹象表明工作区是旧快照；不触发阻塞停止条件。

## 2. 真实运行时配置（仅脱敏字段）

来源：`backend/xueya/config.py` 与 `.env`（只核对键名与以下非敏感字段，未读取/输出任何密钥）：

- 文本模型：`DEEPSEEK_MODEL=deepseek-v4.1-flash`
- 文本端点：`DEEPSEEK_BASE_URL=https://opencode.ai/inference/go/openai/v1`（OpenCode Go 中转，OpenAI-compatible Chat Completions）
- Session header：`x-opencode-session`，由 `DeepSeekProvider.routing_headers()` 用 SHA-256 稳定派生（`backend/xueya/provider.py:86-96`）
- 思考配置：`AI_THINKING_CAPABILITY=enabled`；普通非 deepThink 请求经 `qa_policy.thinking_options()` 默认发送 `thinking={"type":"disabled"}`；`AI_ANSWER_NO_THINKING` 未开启。
- 回退开关：`AI_RAG_GENERAL_FALLBACK=1`（旧 `_learning_stream` 路径；`policy_stream` 自身已内置无证据通用回答）。
- Embedding：`RAG_EMBEDDING_PROVIDER=moark-qwen`，模型 `Qwen3-VL-Embedding-8B`，维度 4096，endpoint `https://api.moark.com/v1`。
- 重要事实：**ZCode 开发 Agent 使用的模型配置不是学涯运行时配置**；学涯运行时由 `load_config()` 读取 `.env`，实际文本 provider 为 `DeepSeekProvider`。
- 实际端点是否支持 `tools` / `tool_choice=auto` / `tool_choice=none` / 思考模式工具往返：**尚未通过真实 API 验证**（无授权，未发起任何付费调用）。Mock 只能证明适配器按 OpenAI-compatible 协议实现，不能证明该中转端点线上支持。

## 3. 当前调用链（真实文件/函数）

### 3.1 HTTP 入口与流式输出

- 路由装配：`backend/xueya/app.py:270` `POST /api/{task:path}`；合法 task：`ai`、`ai/stream`、`agent`、`agent/stream`、`topics`、`questions`、`suggestions`。
- 流式入口：`/api/agent/stream`（前端主助手使用）→ `agent.workflow(value)`（`app.py:289`）；`/api/ai/stream` → `agent.direct(value, stream=True)`（旧 grounded JSON 路径）。
- 非流式 `/api/agent` → `agent.workflow` 等待 `done` 后返回去掉 `type` 的对象（`app.py:303-316`）；`/api/ai` → `agent.direct(stream=False)`。
- 所有 `/api/agent*` 事件经过 `public_api_projector` 投影（`app.py:290-301`），保护平台资料正文。
- SSE 响应：`ClosingStreamingResponse`（`app.py:29`）确保生成器关闭。

### 3.2 主助手 policy 路径（当前默认 ask）

`Agent.workflow`（`backend/xueya/agent.py:398`）：
1. `normalize_request`（`agent.py:46`）：解析 question/mode/history/sourcePolicy/scopeKind/page/deepThink/fastMode/webSearch；`sourcePolicy` 由显式输入或正则 `resolve_source_policy` 决定 strict/augmented。
2. 读取授权 scope、当前 library（`current_library`），按 `documentIds`/`context.library` 过滤；设置 `_scopeLibrary`、`_scopeDocumentIds`、`_allowedSourceIds`、`_previousSourceIds`。
3. **预检索**：非 identity 时立即做一次本地 `lexical(query, library, limit=24)` 并把 hits 放到 context 前面（`agent.py` workflow 内，约 :429-447）。这是旧 prompt context 排序，不是 `RagService`/embedding，但对“自动模式先发起工具请求”构成需要绕开的预检索开销。
4. 创建 run 记录；`mode == 'ask'` → `policy_stream`，其他 mode → `with_general_fallback`（`_learning_stream`）。
5. `policy_stream`（`agent.py:946`）：
   - 身份/问候：本地固定回复，不调模型（:985-1005）。
   - 系统指南问题（`main_is_system_question`）：查 `GuideKnowledge`（本地指南索引，可能用 embedding），不进入课程 RAG（:1007-1055）。
   - 单文档规则计算（队列计算）：本地确定性计算（:1057-1085）。
   - 明确多依赖学习任务：只读 Planner（`learning_integration`，:1088-1110）；个人数据/学习数据：`_fixed_learning_stream`（:1111-1117）。
   - **默认检索**：`_retrieve_full`（`agent.py:544`）→ `ScopeAdapter.search`（`rag_scope_adapter.py:381`）→ `RagService.search`（`rag_service.py:472`，opt-in 快照缓存 `_search_cached:380` / 非缓存 `_search_uncached:491`）。检索内部可能触发 query embedding（`EmbeddingProvider.embed`）：只有 mode != lexical 且文档 embeddingIdentity 匹配时才调用；相关性 gate 在 `RagService._filter_relevant:481`。
   - 若 `webSearch`：按策略决定是否联网（strict 禁止，私有内容过滤）。
   - strict → `_strict_stream`（:1373，claims + 全文核对，fail-closed，不调用通用 fallback）。
   - 默认 augmented → 组装 `Q.augmented_messages`，单次 `self.model.stream(...)` 渐进输出 markdown 信封（`{"answer":"..."}`），`sanitize_citations` 清洗后 `finish`。
   - `_retrieve_full` 的兜底：`ScopeAdapter.search` 异常时对授权 `authorized` 列表做本地 lexical + relevance gate；未命中且有 `previousSourceIds` 时复用上一轮证据。

### 3.3 Provider 协议与流式解析

- `backend/xueya/provider.py`：
  - `DeepSeekProvider.invocation`（:21）：API 并发槽（`platform.resources.acquire_wait('api', ..., purpose='text')`）、执行预算（`ExecutionBudget.model`）、invocation 账本、timing `model_calls`。每次 HTTP 调用结束时 `release()` 释放槽位。
  - `stream`（:184）：POST `{base_url}/chat/completions`，OpenAI Chat Completions SSE，`stream_options.include_usage=True`，`thinking` 可选；解析 `data:` 帧，处理 `reasoning_content`/`content` delta、usage、`finish_reason`、`[DONE]`、缺 `[DONE]` 的 EOF（`require(ended,'AI_INCOMPLETE')`）。
  - `check_finish`（:141）：目前**明确拒绝** `finish_reason=tool_calls/function_call`（`AI_UNEXPECTED_TOOL_CALL`）；`delta.tool_calls` 也直接 raise `AI_UNEXPECTED_TOOL_CALL`（:223）。
  - `choice(payload)`（:147）把 `choices` 为空（usage-only）回退为 `[{}]`。
  - `generate`（:153）非流式同样拒绝 tool_calls。
- 结论：现有 HTTP 客户端、鉴权、限流、账本、SSE 基础可复用；需要最小扩展 tools/tool_choice 请求字段、tool_calls 分片聚合、finish_reason 语义和 reasoning_content 历史透传。

### 3.4 RAG 与证据/权限

- `ScopeAdapter.search`（`rag_scope_adapter.py:381`）：私有 scope + 平台公共资料聚合，按 `document_ids`/budget/limit 过滤，聚合后对每个来源调用 `validate_citation` 再过滤，返回 `status`/`warnings`/`conflicts`/`sources`。
- `RagService.sources`（`rag_service.py:245`）：仅返回已审核、未删除/归档/取代、revision 匹配且有 activeArtifact 的 source；`read`/`_check_source` 校验 chunk id、fileHash、textHash、原文偏移。
- `ScopeAdapter.validate_citation`（:421）：解析公开 alias → 原 source，校验 origin 与 `rag.validate`。
- 缓存/优化开关（默认关闭）：`retrieval_snapshot_cache`、`retrieval_parallel`、`embedding_query_cache`、`embedding_connection_reuse`、`evidence_version_fastpath`、`text_reserved_slots`。
- 现有 `Agent.evidence_current`/`evidence_snapshot` 负责生成中及结束前证据版本再校验。

### 3.5 小涯（companion）

- `POST /api/learning/space/companion/chat`（JSON）与 `/companion/stream`（SSE）：`backend/xueya/companion_api.py:389/404`。
- `companion_stream.py:26`：系统指南问题 → `_system_reply`（指南检索 + 模型润色/本地兜底）；普通问题 → 当前直接 `provider.stream(C._general_messages(...))`，无课程 RAG、无 tools。
- `companion_api._general_reply`（:309）JSON 普通问答同理。
- 现有 `mapCompanionReply`（`chat-service.js`）支持 `sources/links/notices/modelUsed`；前端 `askCompanion`（`frontend/js/app.js:81`）处理 `content`/`done`/`error` 事件，**尚未处理 `workflow.resetAnswer`**（主助手 `chat-service.stream` 已支持，约 :296-305）。

### 3.6 前端事件契约

- 主助手：`frontend/js/services/chat-service.js:262` `stream()` → 请求 `/api/agent/stream`（`workflow=true`）或 `/api/ai/stream`。
  - `content`：`format:"markdown"` 的 `{"answer":"..."}` 分片信封；`done` 用完整 `answer` 替换流式文本，不重复追加。
  - `workflow`：progress 标签；`resetAnswer:true` 会清空当前流式草稿/正文（`chat-service.js:297-304`）。
  - `draft`/`draft.reset` 兼容逻辑存在。
  - 失败且无正文：`streamFailure()` 返回 `sources:[]`，不展示未核实 hits。
- 小涯：`frontend/js/app.js:81` `askCompanion()` 先调用 `/companion/stream`，解析 `content`/`done`/`error`，失败或不可用时回退 `/companion/chat` 再回退主助手。

## 4. 基线测试结果（2026-12-20，本轮开始前）

- 后端定向套件：
  `.venv\Scripts\python.exe -m pytest -q tests/python/test_qa_refactor_acceptance.py tests/python/test_rag_general_fallback.py tests/python/test_agent_p0.py tests/python/test_fast_qa.py`
  → **132 passed in 35.10s**
- 前端：
  `node scripts/test.js --frontend`（使用本机 Codex 内置 Node v24.14.0 运行；系统 PATH 无 node）
  → **112 passed / 0 failed**
- DSH 报告记录的全量后端基线（本轮未重跑 18 分钟全量）：`reliability/full-backend.log` 1360 passed / 7 skipped / 1 failed（失败项为修复前单字“树”，随后该文件 9 passed）。
- 本轮后续会运行定向新测试、相关回归和前端测试；全量是否重跑见 TEST_REPORT.md。

## 5. 最小改造点与方案映射

| 方案阶段 | 现有落点 | 计划改动 |
|---|---|---|
| 阶段 1 工具与自动模式策略 | `qa_policy.py`、`config.py` | 新增 `XUEYA_QA_AUTO_RAG`（默认关闭 bool）、`search_course_knowledge` 工具 schema、自动模式系统提示、参数白名单校验；仅对声明支持 tools 的 provider 生效 |
| 阶段 2 Provider 工具协议 | `provider.py:184` `stream` | 支持 `tools/tool_choice` 请求字段；聚合 `tool_calls` 分片（id/type/name/arguments、多 index、usage-only、reasoning_content 分离）；`finish_reason=tool_calls` 仅在 tools 允许时合法；`tool_choice=none` 下再返回工具调用报错；保持旧调用方无 tools 时行为不变 |
| 阶段 3 接现有 RAG | `agent.py:544` `_retrieve_full`、`rag_scope_adapter.py:381` | 工具执行复用 `_retrieve_full`（增加 query override / 禁用 previous fallback 选项）；权限、documentIds、相关性 gate、证据版本校验全部沿用；工具结果结构化限长；维护 source_id 映射 |
| 阶段 4 编排/开关/资源 | `agent.py:398 workflow`、`:946 policy_stream`；`companion_api.py`/`companion_stream.py` | 自动候选时跳过 workflow 的预 lexical 排序；在 `policy_stream` 默认 augmented 分支接入 auto-RAG（direct/tool 两态，最多 2 文本 + 1 检索，第二轮 `tool_choice=none`）；strict/显式选中文档/平台结构化/webSearch 保持旧路径；小涯普通问答同样接入；首轮连接关闭后再检索、再第二轮；沿用 ExecutionBudget deadline；遥测补齐 route/ragCalls/toolCalls/activeStage 等 |
| 阶段 5 前端与测试 | `chat-service.js`、`app.js`、`tests/` | 主助手混合流用现有 `workflow.resetAnswer` 清草稿；小涯 `askCompanion` 支持 reset/progress；新增 mock 后端协议/安全/取消/权限测试、路由 JSONL、前端单元格测试与浏览器 mock 验收 |
| 阶段 6 基准 | `performance-optimization/` | 新增隔离 mock 基准脚本，比较 flag off/on 实际调用计数与耗时（明确 mock 非真实性能），真实 API 仅给方案不执行 |
| 阶段 7 交付 | `docs/qa-auto-rag/` | BASELINE / IMPLEMENTATION / TEST_REPORT / BENCHMARK_REPORT / ROLLBACK / FINAL_HANDOFF |

## 6. 风险与阻塞判断

- 无“必须改数据库 schema / 生产配置 / 密钥 / 换供应商”的阻塞；按方案直接进入实现。
- 主要未验证风险：
  1. OpenCode Go 实际端点是否接受 `tools` + `tool_choice=auto`，以及 tool 历史后 `tool_choice=none` 是否合法；未获真实 API 授权前只能按 OpenAI-compatible 协议实现并用 mock 验证。
  2. 思考模式下 `reasoning_content` 跨 tool turn 的透传要求（代码会按 OpenAI-compatible 字段保留并回传，待实际端点验证）。
  3. 现有 `.env` 中 `AI_THINKING_CAPABILITY=enabled` 仅为配置值，不等于验证了带 tools 的思考模式；默认普通问答仍发 `thinking={"type":"disabled"}`。
- 本轮默认 `XUEYA_QA_AUTO_RAG=0`，生产行为保持原状；所有真实付费验证留待用户授权。
