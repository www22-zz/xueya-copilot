# 按需 RAG 工具调用：最终交接（FINAL_HANDOFF）

日期：2026-12-20
结论一句话：**实现与离线 mock 验收完成（默认开关关闭，待真实端点验收/上线批准）；真实付费 API 未调用，实际端点 tools 能力未验证，不得宣称生产已通过。**

## 1. 完成项

- 阶段 0：完成工作区/DSH 交接核查，写入 `docs/qa-auto-rag/BASELINE.md`；确认分支 `codex/fix-learning-load-acceptance`、HEAD `e38871d` 与 208 条未提交/未跟踪路径均保留，未 reset/clean/切分支。发现并补齐 `qa_latency.activeStage` 与报告不一致的缺口。
- 阶段 1–4：
  - `backend/xueya/auto_rag.py`：`search_course_knowledge` schema、严格参数校验、tool_calls 预算/拒绝策略、bounded tool result、自动提示、assistant/tool 消息构造。
  - `backend/xueya/provider.py`：OpenAI-compatible `tools/tool_choice` 请求、native tool_calls 分片聚合（id/name/arguments/index、usage-only、reasoning_content）、终端 finish 校验、`tool_choice=none` 禁止再调工具；保留旧调用方行为。
  - `backend/xueya/agent.py`：`XUEYA_QA_AUTO_RAG` 隔离；默认 ask/augmented 自动 direct/tool 两态（direct 1 文本/0 RAG/0 embedding；tool 最多 2 文本/1 检索/第二轮关闭工具）；复用 `_retrieve_full → ScopeAdapter → RagService` 权限/相关性/证据版本校验；跳过自动候选 workflow 预 lexical 排序；共享 ExecutionBudget/deadline；取消、stale、partial、unavailable、预算耗尽、第二轮再调工具等保护；遥测 route/ragCalls/toolCalls/decisionMs/activeStage 等。
  - 小涯：`companion_stream.py` + `companion_api.py` 支持同源自动 RAG（SSE/JSON），复用 `Agent._retrieve_full`，来源经 `public_api_value` 投影；混合流 reset；前端 `askCompanion` 处理 `workflow.resetAnswer/progress`；`chat-service` 增加 `augmented-rag` 中文标签。
  - strict/显式选中文档/平台结构化/webSearch/旧 `/api/ai*` 均保持原路径。
- 阶段 5 测试：
  - 新增 62 项后端自动 RAG 测试（含 40 条路由 JSONL 结构/安全校验）、前端 115 项（新增 3 项）；相关后端回归 **452 passed / 3 skipped**；全量后端回归（本地可写 TEMP + Node PATH 隔离环境）**1427 passed / 3 skipped / 0 failed in 651.29s**，详见 `docs/qa-auto-rag/TEST_REPORT.md` 与 `evidence/full-backend.log`。
  - 真实浏览器 mock 验收 `scripts/check_auto_rag_browser.py`：**ok=true**（桌面+移动端，主助手 direct/tool/混合流/取消/旧 JSON/课程切换、小涯 direct/tool/混合流；无 pageerror）；证据 `docs/qa-auto-rag/evidence/browser-acceptance.json`、`browser-acceptance.log`、`browser-desktop.png`、`browser-mobile.png`。
- 阶段 6 mock 基准：`scripts/bench_qa_auto_rag.py` 输出 `evidence/benchmark-auto-rag.json`，详见 `BENCHMARK_REPORT.md`（标明了 mock 延迟、调用计数与冷/暖态；不代表真实性能）。真实 API 最小探测方案与硬预算已写入 `BENCHMARK_REPORT.md`，**未执行**。
- 阶段 7 交付文档：本目录下 BASELINE.md、IMPLEMENTATION.md、TEST_REPORT.md、BENCHMARK_REPORT.md、ROLLBACK.md、FINAL_HANDOFF.md 与 evidence。

## 2. 未完成 / 未验证 / 阻塞项

- **真实付费 API 未授权，调用数=0**：未验证 OpenCode Go `deepseek-v4.1-flash` 是否接受 `tools + tool_choice=auto`、工具历史后的 `tools + tool_choice=none`、以及思考模式 `reasoning_content` 跨工具轮透传；不能标记“实际端点原生工具调用已验证”。
- **真实路由准确率未验证**：`auto_rag_routing.jsonl` 的 mock 只验证编排/宿主级规则；DIRECT 直答率/TOOL_REQUIRED 召回率需授权真实模型评测（目标 ≥90%/≥95%，strict/权限 100% 为验收目标，不是当前已达成事实）。
- **真实性能与费用未测**：mock 基准的耗时由明确的模拟 sleep 组成，不是生产首字/总耗时；真实 Embedding/LLM 延迟、token/费用、真 provider 取消释放需授权实测。
- **生产未变更**：未重启生产、未改生产 `.env`/DB/凭据、未 commit/push/deploy；生产当前仍保持旧代码行为（无论代码是否已部署，`XUEYA_QA_AUTO_RAG` 默认 0；本轮代码仅在本地工作区）。
- 已知实现边界（详见 IMPLEMENTATION.md 第 7 节）：`/api/ai` 旧直连接口未接入自动模式；小涯 JSON 在自动模式下内部消费流事件；工具结果最多 4 来源/摘要 ≤1200 字符；不启用证据 fastpath/文本预留槽位。
- 既有 DSH 移交遗留：生产进程异常根因、真实 provider 取消原因、真实向量召回分数仍需生产日志/授权实测，不是本轮自动 RAG 方案自动修复内容。

## 3. 需要用户决定/授权的下一步

1. **是否授权真实 API 最小能力探测**（硬上限 4 文本 HTTP + 0–1 Embedding，不重试、隔离测试账号/临时 DB/合成教材、费用上限由你确认）；只有完成 tool round-trip 才把端点标记为“原生工具调用已验证”。
2. 探测通过后，是否在隔离环境运行 40 条固定路由/回答质量评测（另批预算与硬上限；建议先 5 组配对再扩至 ≥30 条分层）。
3. 是否安排维护窗口将本轮代码加载到生产并以 `XUEYA_QA_AUTO_RAG=0` 部署，随后在维护窗口开启 `XUEYA_QA_AUTO_RAG=1` 灰度并观察失败率/首字/取消/费用；回滚见 ROLLBACK.md（关闭开关即可，无需数据迁移）。
4. 如实际端点不支持 tools/`tool_choice=none`，保持开关 0 使用旧路径；是否调整第二协议（例如省略 tools 仅保留 tool 历史）需先授权真实探测后再定，不在本轮擅自换供应商。

## 4. 关键命令与证据路径

```powershell
# 新增自动 RAG 测试
.venv\Scripts\python.exe -m pytest -q tests/python/test_qa_auto_rag.py tests/python/test_qa_auto_rag_extended.py tests/python/test_qa_auto_rag_companion.py tests/python/test_qa_auto_rag_routing.py
# 相关回归
.venv\Scripts\python.exe -m pytest -q tests/python/test_qa_refactor_acceptance.py tests/python/test_rag_general_fallback.py tests_python/test_companion_api.py
# 前端
node scripts/test.js --frontend
# 浏览器 mock 验收
.venv\Scripts\python.exe scripts/check_auto_rag_browser.py
# mock 基准（真实 API 预算未执行）
.venv\Scripts\python.exe scripts/bench_qa_auto_rag.py
```

证据目录：`docs/qa-auto-rag/evidence/`（baseline/targeted/full-backend、frontend、browser json/log/png、benchmark json/log）。

## 5. 生产配置是否改变

- 否。未编辑真实 `.env`，未启用 `XUEYA_QA_AUTO_RAG`，未修改数据库/凭据/服务、未重启、未 commit/push。当前唯一与生产相关的代码默认值：`qa_auto_rag=False`，旧行为优先。
