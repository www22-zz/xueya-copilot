# 按需 RAG 工具调用：测试报告（TEST_REPORT）

日期：2026-12-20
性质：全部为离线 mock / 隔离临时数据库 / 隔离本地浏览器 mock；**未调用真实付费 API**，未改生产数据库/配置，未重启生产，未 commit/push。

## 1. 基线（修改前）

- 后端定向：`.venv\Scripts\python.exe -m pytest -q tests/python/test_qa_refactor_acceptance.py tests/python/test_rag_general_fallback.py tests/python/test_agent_p0.py tests/python/test_fast_qa.py` → **132 passed in 35.10s**
- 前端：`node scripts/test.js --frontend` → **112 passed / 0 failed**
- 说明：系统 PATH 无 node，本机前端测试使用 Codex 安装目录内 Node v24.14.0 执行；项目脚本仍为 `scripts/test.js --frontend`。

## 2. 新增自动 RAG 测试

新增文件：
- `tests/python/test_qa_auto_rag.py`
- `tests/python/test_qa_auto_rag_extended.py`
- `tests/python/test_qa_auto_rag_companion.py`
- `tests/python/test_qa_auto_rag_routing.py`
- `tests/fixtures/auto_rag_routing.jsonl`（40 条固定路由种子：DIRECT/TOOL_REQUIRED/OPTIONAL/STRICT_FAIL_CLOSED/PLATFORM/EXPLICIT/SECURITY_BOUNDARY）
- `tests/unit/qa-auto-rag.test.js`

命令与结果：

```
.venv\Scripts\python.exe -m pytest -q tests/python/test_qa_auto_rag.py tests/python/test_qa_auto_rag_extended.py tests/python/test_qa_auto_rag_companion.py tests/python/test_qa_auto_rag_routing.py
→ 62 passed in 8.53s
```

覆盖要点（全部为 mock / 受控 fixture）：
1. **direct SSE**：1 次文本请求、`tools + tool_choice=auto`、0 RagService.search、0 query embedding、0 sources；`content` 在 done 前到达；无 retrieve 阶段；workflow 预 lexical 排序被跳过（monkeypatch 断言不调用 lexical）；`timings.route=auto-direct`、`ragCalls=0`、`decisionMs` 记录。
2. **direct JSON**：`POST /api/agent` 1 次文本、0 检索，保留原 JSON 字段/`ok`/`sources`。
3. **tool-call SSE**：分片 `id/type/name/arguments` 重组、重复 id/name 不重复拼接、usage-only 帧、`[DONE]`；助手 tool_calls 消息匹配 `tool_call_id`、reasoning_content 透传；第二轮 `tool_choice=none`；2 文本请求、1 检索、0 embedding（本地 lexical seed）；引用清洗与来源映射正确；tool result 不泄漏 quote 元数据/内部字段。
4. **混合 content + tool_call**：先输出草稿后工具调用 → `workflow.resetAnswer=true`，最终 `done.answer` 不含草稿、无重复；前端 `chat-service` 单测断言 reset 清空草稿并只展示最终答案。
5. **非法/越权/多工具**：未知工具 `TOOL_FORBIDDEN`、错误 JSON/额外字段/空或超长 query `INVALID_TOOL_ARGUMENTS`、缺失 id/超 8 个调用协议错误 → 0 检索、0 第二轮调用、终态 unavailable；重复调用/多合法调用 → 最多 1 次检索，其余返回 `DUPLICATE_TOOL_CALL` / `TOOL_BUDGET_EXCEEDED` 结构化拒绝并被正确匹配 tool_call_id；第二轮意外再返回工具调用 → `AI_UNEXPECTED_TOOL_CALL`、无第三次请求。
6. **空检索/弱 lexical**：Dijkstra 弱词源被相关性 gate 过滤，tool result `status=empty`；模型输出中的伪引用 `[1]` 被移除、sources=[]；通用回答不冒充课程依据。
7. **权限隔离**：跨课程、跨用户私有 source 均不进入 tool result/prompt/done；`documentIds` 全量超集（浏览器默认）仍可自动；`scopeKind=explicit`/实际收窄 `documentIds`/`documentIds` 子集走旧路径且只给选中资料。
8. **严格模式/平台路径**：flag on 时 strict 无证据仍 fail-closed、0 模型调用、0 工具；系统指南、固定个人数据工具（错题本）、`webSearch` 仍走旧路径；队列规则计算存在时不覆盖原有计算提示路径（代码判断 `calculated is None`）。
9. **证据版本校验**：第二轮生成过程中 source 被修改 → 返回 `answerStatus=stale`/`STALE_EVIDENCE`，撤回正文与引用，不保留旧来源。
10. **失败/超时/预算/取消**：
    - 首轮断流/工具分片无终态 → `AI_INCOMPLETE`，0 检索；首轮 timeout → `AI_TIMEOUT` 不重试；第二轮截断有部分正文 → `partial` + `ANSWER_PARTIAL`；第二轮只有 reasoning → `AI_EMPTY` unavailable 且 reasoning 不混入正文。
    - 共享 `ExecutionBudget`：`run_model_calls=1` 时第一次调用后第二轮被拒 `AI_MODEL_BUDGET_EXCEEDED`，实际仅 1 次 HTTP 请求、1 次检索。
    - 检索异常 → tool result `status=error`，在剩余期限内允许一次正常续答，notice `AUTO_RAG_RETRIEVAL_ERROR`。
    - 取消：首轮流中途取消 run 记录 `status=cancelled`/`failure=STREAM_CANCELLED`；第二轮取消保持 2 次模型调用且不启动第三次；`BlockingStream` 取消测试确认 httpx 上游关闭且 `platform.resources.stats()['active']['api']==0`。
11. **Provider 协议单测**：分片聚合、usage-only、reasoning 分离、无 tools/`tool_choice=none` 拒绝工具调用、有工具片段但无 terminal finish 拒绝、`finish_reason=length` 拒绝、空 `tool_calls: []` 帧容错；参数白名单单测。
12. **小涯**：SSE 与 JSON 双入口 direct（1 模型/0 RAG）与 tool（2 模型/1 RAG）；混合流 reset；来源投影/展示；flag off 保持旧单次调用且无 tools；平台受保护来源不泄漏正文（经 `public_api_value`）。
13. **向量 embedding 计数**：controlled embedding + install_vectors 证明 direct 路径 `embed.calls==[]`，真实工具检索恰好 1 次 `query=True` embedding。

路由 JSONL 说明：离线 mock 只能证明编排/宿主级规则与 fixture 结构，**不能证明真实模型自主路由准确率**；`test_routing_dataset_has_required_shape_and_seed_cases` 校验 ≥30 条与标签，`test_strict_seed_questions_fail_closed_with_flag_on_without_model_calls` 验证 strict 种子在 flag on 下 fail-closed；真实路由评估需另行授权付费 API（见 BENCHMARK_REPORT.md 的最小验证方案）。

## 3. 相关后端回归（修改后）

```
.venv\Scripts\python.exe -m pytest -q \
  tests/python/test_qa_auto_rag*.py \
  tests/python/test_qa_refactor_acceptance.py tests/python/test_rag_general_fallback.py \
  tests/python/test_rag.py tests/python/test_rag_boundary_and_blackbox.py \
  tests/python/test_chat_answer_boundary.py tests/python/test_chat_experience.py \
  tests/python/test_chat_latency.py tests/python/test_general_chat_format.py \
  tests/python/test_fast_qa.py tests/python/test_fast_mode.py tests/python/test_draft_stream.py \
  tests/python/test_agent_p0.py ... test_agent_p5.py \
  tests/python/test_answer_cache.py tests/python/test_performance_optimization.py \
  tests/python/test_final_acceptance_fixes.py tests/python/test_provider_connectivity.py \
  tests/python/test_moark_rag.py tests/python/test_api_agent.py \
  tests_python/test_companion_api.py tests_python/test_companion_knowledge.py \
  tests_python/test_providers.py tests_python/test_qa_timing.py tests_python/test_api_queue.py
→ 452 passed, 3 skipped in 105.56s
```
日志：`docs/qa-auto-rag/evidence/targeted-backend.log`

## 4. 前端测试

```
node scripts/test.js --frontend
→ tests 115, pass 115, fail 0
```
新增 `tests/unit/qa-auto-rag.test.js` 3 项（resetAnswer 混合流、direct markdown 映射、小涯 `augmented-rag` 映射与 source chips）；日志：`docs/qa-auto-rag/evidence/frontend-tests.log`。

## 5. 真实浏览器 mock 验收（隔离本地服务 + FakeAuto + 临时 DB）

命令：`.venv\Scripts\python.exe scripts/check_auto_rag_browser.py`
结果：**ok=true**；无桌面/移动端 pageerror；所有 API 响应 200；无真实模型/付费调用。
证据：`docs/qa-auto-rag/evidence/browser-acceptance.json`、`browser-acceptance.log`、`browser-desktop.png`、`browser-mobile.png`。

实测摘要（Chrome headless，1280×900 桌面 / 390×844 移动）：
- 主助手 direct：首可见 464ms（mock 延迟 0.8s 内，`finished_at=null` 时已出现“根据课程资料，冒泡排序”），模型调用 1、RAG 检索 0、citation chip 0、工具参数 auto/tools 已发送。
- 主助手 tool：首可见 295ms（同上），模型调用 2、RAG 检索 1、第二轮 tool_choice=none、1 个 citation chip、来源“队列笔记 · 第 1 页”可见、非法 `[9]` 未泄漏。
- 主助手混合流：无“草稿答案”泄漏、最终回答只出现 1 次、模型调用 2、来源 1。
- 小涯来源折叠标题已改为通用“参考资料依据 1 处”（课程与指南共用），浏览器证据已更新。
- 取消：点击停止后 UI 显示已停止，FakeAuto finally 观察到 `provider_cancelled=1`（底层流取消已传播；真实 provider 需真实 API 验证）。
- 旧 JSON：`/api/learning/space/companion/chat` status=200 ok=true engine=augmented-rag sources=1。
- 小涯：direct 首可见 20.7ms、模型 1/RAG 0；tool 首可见 100.9ms、模型 2/RAG 1、来源按钮 1、`source_title_visible=true`、`[9]` 未泄漏；混合流无草稿泄漏且最终回答 1 次。
- 课程切换：通过现有“管理课程”对话框创建新课程并切换，再切回课程默认；对话框关闭、聊天输入仍可见（`created_and_switched=true, switched_back=true`）。
- 移动端：主输入与小涯输入可见；小涯 direct 首可见 21.3ms，无错误。
- 说明：隔离浏览器环境无真实 embedding（出现 `EMBEDDING_UNAVAILABLE` 降级提示属预期）；截图/日志为 mock 验收，不等于真实模型/生产性能。

## 6. 全量后端回归

命令：
```
TEMP=...\\.tmp\\test-temp TMP=...\\.tmp\\test-temp TMPDIR=...\\.tmp\\test-temp \
PATH=<含 node.exe 的目录>:$PATH \
.venv\\Scripts\\python.exe -m pytest -q
```
结果：**1427 passed, 3 skipped, 0 failed in 651.29s (0:10:51)**；日志 `docs/qa-auto-rag/evidence/full-backend.log`（退出码文件 `full-backend.exit` = 0）。

环境说明：本机系统默认 `C:\\Users\\...\\AppData\\Local\\Temp` 无写权限且系统 PATH 无 node。首次全量运行因临时目录/Node/C 编译器环境失败（如 `sqlite3.OperationalError: unable to open database file`、gcc `Cannot create temporary file ... Permission denied`、依赖 node 的测试找不到命令），随后在本地可写 TEMP 与含 Node 的 PATH 下单独重跑全量，**0 失败**；上述失败属于测试运行环境而非本次代码回归。

## 7. 未验证 / 跳过项

- 真实 OpenCode Go 端点是否接受 `tools` + `tool_choice=auto`、tool 历史后 `tools + tool_choice=none`、思考模式 `reasoning_content` 透传：未授权，未调用真实 API；仅按 OpenAI-compatible 协议与 mock 验证。
- 真实 LLM 语义路由准确率（DIRECT/TOOL_REQUIRED 分类目标 ≥90%/≥95%）：需真实 API 授权后评测，mock 不宣称通过。
- 真实 provider 的底层取消/连接关闭、真实 embedding 延迟与费用：未验证；mock 取消只证明适配器/编排关闭路径。
- 生产服务重启/加载本改动、生产 DB/配置变更：未执行，等待用户决定维护窗口。
- 原始 DSH 报告中的生产进程异常根因、真实向量召回分数：仍未在本轮解决/验证。
