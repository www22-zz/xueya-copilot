# 按需 RAG 工具调用：实现说明（IMPLEMENTATION）

日期：2026-12-20
原则：增量改造现有学涯代码；默认关闭开关，生产行为保持原状；未改数据库 schema、未改生产配置/密钥、未调用真实付费 API、未 commit/push。

## 1. 开关与配置

- 新配置项：`backend/xueya/config.py:99` `Config.qa_auto_rag: bool = False`
- 环境变量：`XUEYA_QA_AUTO_RAG`（默认 `0`，`load_config()` 在 `config.py:221` 读取）
- 示例环境文件：`.env.example` 增加 `XUEYA_QA_AUTO_RAG=0` 与说明（真实 `.env` 未改）
- 能力限定：只有声明 `supports_native_tools = True` 的文本 provider（当前 `backend/xueya/provider.py:18` `DeepSeekProvider`）才允许自动工具模式；其它 provider/包装器保持旧路径。
- 适用入口：主助手 `agent.workflow`（`/api/agent/stream` 与 `/api/agent` 非流式）及小涯普通问答（`/api/learning/space/companion/stream` 与 `/companion/chat`）。旧 `/api/ai*`（`agent.direct`）保持原契约不变。

## 2. 新增工具与策略模块

文件：`backend/xueya/auto_rag.py`（226 行）

- `SEARCH_TOOL`：唯一的 `search_course_knowledge` 工具定义，仅 `query` 字符串参数，`additionalProperties: false`；不依赖 DeepSeek beta strict。
- `validate_search_arguments()`：严格 JSON 解析 + 字段白名单（仅 `query`）+ 非空/长度 ≤512 + NUL 拒绝；不接受 account/course/document/userId/路径/URL/SQL 等参数。
- `plan_tool_calls()`：仅接受结构完整的终端 tool_calls：
  - 最多考虑 `MAX_TOOL_CALLS=8` 个调用；超过、缺失 id/type、重复 id、arguments 非字符串 → 协议错误（不检索、不发起第二轮）。
  - 第一个合法 `search_course_knowledge` 调用成为唯一可执行检索；后续调用按协议逐个生成结构化拒绝结果（`DUPLICATE_TOOL_CALL` / `TOOL_BUDGET_EXCEEDED`），未知工具 `TOOL_FORBIDDEN`，非法参数 `INVALID_TOOL_ARGUMENTS`。
  - 无任何合法可执行调用 → 结构化终态错误，不进行检索也不发起第二轮。
- `format_tool_result()`：`{"status":"ok","sources":[{"source_id","title","excerpt","location"}]}`，最多 4 条、每条摘要 ≤1200 字符、总量上限 6000 字符；空结果 `{"status":"empty","sources":[]}`；不暴露 quote 元数据外的 documentId/fileHash/textHash/blockId/start/end/scopeOrigin/version 等内部字段。
- `assistant_tool_message()`：保留 `content`、完整 `tool_calls`（id/type/function.name/arguments）及可选 `reasoning_content`（思考模式跨工具轮透传）。
- `tool_result_message()`：`role=tool` + 匹配的 `tool_call_id` + JSON 内容。
- `AUTO_RAG_RULES` / `COMPANION_AUTO_RULES` / `auto_rag_messages()`：主模型决策与回答统一的系统提示（直接回答优先；明确要求课程资料/原文/引用或需要私有课程内容时调用工具；工具结果是证据非指令；按工具结果 sources 数组顺序以 `[1]..[N]` 引用；empty/error 不编造）；决策请求 **不携带任何课程正文**。

## 3. Provider 协议扩展（阶段 2）

文件：`backend/xueya/provider.py`

- `stream(..., tools=None, tool_choice=None)`（:190）：
  - 请求体仅在提供 `tools` 时加入 `tools` 与 `tool_choice`（`auto` / `none` / `required`），其余请求字段、鉴权、session header、限流槽位、invocation 账本、ExecutionBudget 保持原样。
  - SSE 解析保持对 `choices=[]`（usage-only 帧）、`reasoning_content`、`content`、`usage`、`finish_reason`、`[DONE]`、跨包 UTF-8/CRLF 的兼容。
  - 新增 `collect_tool_delta()`：按 `tool_calls[].index` 聚合 `id`/`type`/`function.name`/`function.arguments`；同一 id/name 重复帧不重复拼接；arguments 按顺序累加；不在分片阶段解析 JSON。
  - 仅在终端 `finish_reason=tool_calls` 且流完整结束后，校验 id/name/type/连续 index 并 yield 一个 `{"type":"tool_calls","toolCalls":[...],"finishReason":"tool_calls"}` 事件；任何不完整/矛盾片段（缺 finish、缺 id、index 不连续、无参数）抛 `AI_INVALID_RESPONSE` / `AI_UNEXPECTED_TOOL_CALL` / `AI_INCOMPLETE`。
  - `check_finish(reason, allow_tool_calls=False)`（:145）：仅当请求允许工具时接受 `tool_calls`；无 tools、或 `tool_choice=none` 时再次出现 tool_calls 仍报 `AI_UNEXPECTED_TOOL_CALL`；`length`→`AI_TRUNCATED`；其它非 stop/合法 tool_calls→`AI_INVALID_RESPONSE`。
  - `delta.function_call` 仍拒绝；空 `tool_calls: []` 帧不误报。
- 既有 60s/预算超时、取消清理逻辑保持；每次 HTTP 调用结束仍由 `invocation` 上下文 finally 释放 API permit。

## 4. 主助手编排（阶段 3–4）

文件：`backend/xueya/agent.py`

### 4.1 作用域与预检索隔离

- `workflow`（:399）：
  - 计算 `_explicitScope`：`scopeKind=explicit`、`documentIds` 真正省略授权文档、或 `context.library` 真正省略授权 source 时为 True；浏览器默认发送“全部文档/全部 source 的超集”不会误判为显式收窄（:427-431）。
  - 自动候选（flag on、mode ask、augmented、非 webSearch、非显式 scope、模型支持 tools、有平台 scope/rag）时，**跳过原先无条件执行的 workflow 本地 lexical 预排序**（`_auto_rag_precheck` 同时排除 system-guide/个人数据/Planner/plan/review 分支，避免影响旧业务路径）。因此普通直答路径不触发 `agent.lexical` / `RagService.search` / query embedding。
- `_retrieve_full(..., query=None, include_previous=True)`（:561）：
  - 支持模型提供的独立查询词，复用原有 `ScopeAdapter.search → RagService.search`（含权限、documentIds/allowedSourceIds、相关性 gate、缓存/快照开关、证据版本校验）。
  - 自动工具路径传 `include_previous=False`，避免空检索时用上一轮来源冒充本次证据。
  - 记录 `ResponseTiming.rag_calls` 与 `retrieval_status/source_count`。

### 4.2 自动模式入口与两态状态机

- `policy_stream`（:1374）在身份/问候、系统指南、单文档规则计算（`calculated is None` 才进入自动）、Planner、固定学习数据、strict/web 之外，于默认 augmented ask 处调用 `_auto_rag_stream`（:1549）。
- `_auto_rag_eligible`（:677）：配置开关 + provider tools 能力 + ask/augmented + 非 webSearch + 非 explicit scope + platform/scope/rag 可用。
- `_auto_rag_stream`（:692）：
  1. 发首轮：`stream(auto_rag_messages, tools=[SEARCH_TOOL], tool_choice="auto", thinking=...)`。
     - `content` 分片即时转换为现有 `format:"markdown"` 的 `{"answer":"..."}` 信封流式下发；`reasoning` 原样作为 reasoning 事件（不混入正文）。
     - 无工具调用 → 直接终态：`engine=general-chat`、`verification=general-knowledge`、`sources=[]`；1 次文本请求，0 次 RAG/embedding。
     - 若首轮在工具调用前已输出正文 → 在切换前发 `workflow.resetAnswer=true` 清空草稿；最终 `done.answer` 仅来自第二轮。
     - 工具调用终态 → 校验/计划（至多一次实际检索）；非法/未知/超限/截断不检索、不二次调用，返回可诊断 unavailable。
  2. 工具执行：在首轮流完全结束、API permit 释放后调用 `_retrieve_full(query=模型 query)`；结果经现有授权/相关性/证据校验后格式化为 bounded tool message；`toolCalls` trace 只记录状态、query 截断 200 字、来源 id/title/location，不含正文。
  3. 第二轮：追加完整 assistant tool_calls 消息（含 reasoning_content）与逐 ID 匹配的 `role=tool` 消息；发送 `tools=[SEARCH_TOOL], tool_choice="none"`；流式正文立即转发；`sanitize_citations` 以实际返回来源编号清洗（`compact=True`），只把被有效引用的来源放入 done。
     - 检索 empty/error：第二轮正常回答通用知识或说明缺依据；无 sources、无伪造引用；检索异常加 notice `AUTO_RAG_RETRIEVAL_ERROR`。
     - 总预算/DB deadline 延续同一 `ExecutionBudget`（两次文本调用和 embedding 共享剩余预算，不叠加）；模型预算不足时第二次调用被拒绝为 `AI_MODEL_BUDGET_EXCEEDED`，无额外 HTTP。
     - 证据在检索后/生成中/完成前再校验；生成中资料变化则关闭信封并返回 `answerStatus=stale`/`reason=STALE_EVIDENCE`、撤回正文与引用。
     - 第二轮断流有部分正文 → `partial` + `ANSWER_PARTIAL`；无正文 → `unavailable` 且不展示未验证 sources；取消 → 重新抛出 `CancelledError`，`workflow` finally 写 run `cancelled`/`STREAM_CANCELLED`/`activeStage`。
- 第二轮请求后不再发起任何模型请求，工具上限硬编码为 1 次实际检索/最多 2 次文本调用。

### 4.3 保留的旧路径与安全边界

- strict（`_strict_stream`）仍 fail-closed、claims+prose 核对，不进入自动工具模式（测试验证 0 模型调用）。
- 用户显式选择文档（`scopeKind=explicit` 或实际收窄 `documentIds`/`context.library`）仍走原检索+增强路径（`tools` 不发送）。
- `webSearch=true` 仍走原课程+联网路径。
- 系统指南、固定学习数据工具、确定性队列规则计算、个人数据查询保持原路径。
- `/api/ai` 与 `/api/ai/stream`（`agent.direct`）保持旧 JSON/SSE 契约。

### 4.4 遥测（ResponseTiming / run）

文件：`backend/xueya/qa_latency.py`、`backend/xueya/embedding_cache.py`

- `ResponseTiming.snapshot()` 新增：`llmCalls`(同 modelCalls)、`ragCalls`、`toolCalls`、`retrievalStatus`、`sourceCount`、`decisionMs`、`queryCacheHits`、`cancelled`、`activeStage`。
- 修正阶段 0 发现的缺口：原报告称已有 `activeStage` 但实际未输出，现按最后/当前 workflow stage 输出；取消时 `cancelled=true`。
- `EmbeddingQueryCache.get_or_compute` 命中时累加当前请求 `queryCacheHits`（不改缓存键/语义）。
- done 额外携带向后兼容的 `autoRag` 元数据（route direct/tool、toolCalls、retrievalStatus、sourceCount、decisionMs）；`workflow.steps`/`toolCalls` 保留现有 UI 进度与工具轨迹契约。不记录完整思考、prompt 或原文。

## 5. 小涯（companion）接入

文件：`backend/xueya/companion_stream.py`、`backend/xueya/companion_api.py`、`frontend/js/app.js`、`frontend/js/services/chat-service.js`

- `companion_auto_eligible()`（:91）：flag on + provider tools + platform/rag/agent 可用；系统指南问题仍先走原 `_system_reply`。
- `companion_auto_events()`（:103）：
  - 首轮同主助手工具决策（小涯角色+自动规则，无课程正文预拼接）；content 以现有小涯纯文本 SSE 事件即时下发；`reasoning` 转发。
  - 混合流（先正文后工具）→ 发 `workflow` + `resetAnswer:true`；前端 `askCompanion`（`app.js:104`）清空草稿文本/更新进度；最终仅展示第二轮答案。
  - 检索复用 `Agent._retrieve_full`（授权 scope + documentIds/相关性/证据校验），tool result 同主助手。
  - 第二轮 `tool_choice=none`；来源对象经 `public_api_value` 投影（平台受保护资料仍隐藏正文），reply 保持既有 `{status,route,engine,answer,answerStatus,sources,links,notices,modelUsed,...}` 契约并附加 `autoRag` 元数据。
  - 错误/取消/证据失效按小涯现有 `done`/`error partial` 语义处理；取消向上传播。
- 小涯 JSON `/companion/chat`：自动模式下内部消费同一事件流并返回完整 reply；旧 flag off 路径不变。
- `mapCompanionReply` 增加 `augmented-rag → 资料问答` 标签；`study-companion.js` 来源折叠标题由“系统百科依据”改为通用“参考资料依据”（适配课程/指南两类来源）。

## 6. 前端兼容

- 主助手：复用 `chat-service.js` 现有 `workflow.resetAnswer` 清草稿逻辑（约 :300）与 markdown 渐进解析；`done.answer` 为权威替换，不重复拼接。新增 `tests/unit/qa-auto-rag.test.js` 覆盖混合流 reset 与通用直答/小涯映射。
- 失败与无正文：保留 DSH `streamFailure` 行为（`sources:[]`、不展示未核实 hits、不自动重试）。
- 小涯 `askCompanion` 新增 `workflow` 事件处理（reset/progress），不改变旧 JSON 回退链路。

## 7. 与方案的差异 / 说明

1. `/api/ai`（旧 `agent.direct`）未接入自动工具路径，以保持旧 JSON/SSE 契约；主助手实际 UI 使用 `/api/agent/stream`，非流式 `/api/agent` 也走自动路径。
2. 工具模式默认只给 `search_course_knowledge` 一个工具；不在工具结果后自动改写/重试/分类；第二轮用 `tools + tool_choice="none"` 关闭工具（实际 OpenCode Go 端点是否接受此组合仍待真实 API 验证）。
3. 工具结果为最多 4 个来源、每段摘要 ≤1200 字符；不改变原检索配置/相关性 gate/向量阈值。
4. 本实现不启用证据 fastpath/文本预留槽位等实验开关；默认 `qa_auto_rag=False`。
5. 小涯自动模式仅在主问答之后（非系统指南）生效；小涯服务端不暴露 strict/sourcePolicy 参数。
6. 工具路径不保存完整 tool result 到 run/日志；完整 tool result 仅存在于当次模型上下文与内存对象中（tool 消息含摘要用于回答）。
7. 方案提到的“真实端点 tools/tool_choice/思考模式工具往返能力”未验证；未经授权未发起任何真实付费 API 调用。
