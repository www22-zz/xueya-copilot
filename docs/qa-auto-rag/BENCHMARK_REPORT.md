# 按需 RAG 工具调用：基准与验证方案（BENCHMARK_REPORT）

日期：2026-12-20
性质：隔离 mock 基准。**未调用真实付费 API，未在真实端点执行任何请求；以下数字不是生产真实性能/费用。**

## 1. 隔离 mock 基准（flag off vs on）

脚本：`scripts/bench_qa_auto_rag.py`
原始结果：`docs/qa-auto-rag/evidence/benchmark-auto-rag.json`（日志 `benchmark-auto-rag.log`）

环境与口径：
- 临时 SQLite 平台 + 单条合规课程文档/source + 2 维确定性 FakeEmbedding；query cache 为 mock 实现（两态均启用，用于观察暖态命中）。
- FakeModel 模拟延迟明确公开：direct 30ms、tool decision 20ms、tool answer 40ms、legacy answer 35ms；这些 sleep 是人为模拟值，**不代表真实 API 首字/总耗时**。
- 每场景 6 次：第 1 次清空 query cache 为冷态，后 5 次为暖态；报告冷态实测、暖态中位数/P95。
- `modelCalls`=实际模型流调用次数；`ragCalls`=实际 RagService.search 次数；`embeddingHttpCalls`=FakeEmbedding 实际计算次数（query cache 命中为 0）。
- 两态使用同一堂代码版本与同一 mock 模型参数，仅 `qa_auto_rag` 不同。

| 场景 | flag | 冷态耗时 ms | 暖态中位/P95 ms | 模型调用 | RAG 检索 | Embedding 实际调用（冷/暖最大） | 路由/结果 |
|---|---|---:|---:|---:|---:|---:|---|
| 通用问题「什么是快速排序？」 | off | 275.42 | 62.98 / 65.26 | 1 | 1 | 1 / 0 | augmented-general → general-chat, 0 来源 |
| 同上 | on | 43.91 | 48.72 / 49.88 | 1 | 0 | 0 / 0 | auto-direct → general-chat, 0 来源 |
| 明确课程资料「按课程资料说明队列原则」 | off | 64.63 | 63.13 / 65.64 | 1 | 1 | 1 / 0 | augmented-rag, 1 来源 |
| 同上 | on | 98.44 | 105.93 / 109.39 | 2 | 1 | 1 / 0 | auto-tool → augmented-rag, 1 来源 |
| 追问「上一段讲的队列原则是什么？」 | off | 81.74 | 61.84 / 66.26 | 1 | 1 | 1 / 0 | augmented-rag, 1 来源 |
| 同上 | on | 95.90 | 108.18 / 110.36 | 2 | 1 | 1 / 0 | auto-tool → augmented-rag, 1 来源 |
| 空结果「课程资料里量子纠缠怎么讲？」 | off | 60.64 | 63.13 / 66.16 | 1 | 1 | 1 / 0 | augmented-general → general-chat, 0 来源 |
| 同上 | on | 104.67 | 95.21 / 107.59 | 2 | 1 | 1 / 0 | auto-tool（empty）→ general-chat, 0 来源 |
| 严格无证据 fail-closed | off | 14.51 | 15.18 / 17.52 | 0 | 1 | 1 / 0 | strict-rag → unavailable/INSUFFICIENT_EVIDENCE |
| 同上 | on | 9.97 | 11.09 / 13.53 | 0 | 1 | 1 / 0 | strict-rag → unavailable/INSUFFICIENT_EVIDENCE |

解读（仅 mock 事实）：
- **调用次数**：flag on 通用直答从旧路径的 1 文本 + 1 检索 + 1 embedding 降为 **1 文本 + 0 检索 + 0 embedding**；工具路径固定 **2 文本 + 1 检索**（冷态 1 次 embedding，暖态 query cache 命中 0 次实际 embedding）；strict 无证据 fail-closed 两态一致（0 模型调用）。
- **耗时**：mock 下工具路径比旧路径多一次 LLM 往返（由 20/40ms 模拟延迟放大约 +40ms），与方案预期一致，不能把工具路径说成总耗时必然更快；直答路径省掉检索/embedding 与模拟延迟。真实首字/总耗时必须以真实 API 授权实测为准（见第 3 节）。
- 思考模式/真实 SSE 首字、真实网络/队列延迟、真实 embedding 延迟均未在此 mock 基准中覆盖。

### 并发（FakeModel 异步任务，mock 延迟，alternating tool/direct 任务）

| flag | 并发 N | 墙钟 ms | 成功/任务 | 模型调用合计 | RAG 检索合计 | Embedding 实际调用合计 | 结束后 active api 槽位 |
|---|---:|---:|---:|---:|---:|---:|---:|
| off | 1 | 56.62 | 1/1 | 1 | 1 | 1 | 0 |
| off | 2 | 68.39 | 2/2 | 2 | 2 | 1 | 0 |
| off | 4 | 98.05 | 4/4 | 4 | 4 | 0 | 0 |
| on | 1 | 106.72 | 1/1 | 2 | 1 | 1 | 0 |
| on | 2 | 93.36 | 2/2 | 3 | 1 | 0 | 0 |
| on | 4 | 99.27 | 4/4 | 6 | 2 | 0 | 0 |

说明：FakeModel 未经过真实 httpx 队列/平台 API semaphore；`active api` 仅来自平台资源统计（mock 恒为 0），并发数字只证明异步编排、query cache 与无死锁/无异常，不代表真实 provider 并发吞吐。真实 provider 取消释放已由独立单测验证（`test_provider_stream_cancellation_releases_api_permit_and_closes_upstream`）。

## 2. 真实 API 最小能力探测方案（未执行，需用户明确授权）

前置：不得使用生产 DB/配置/密钥；使用隔离测试账号、临时数据库、非敏感问题和合成教材；复用现有 `.env` 实际配置端点（当前 `https://opencode.ai/inference/go/openai/v1`、`deepseek-v4.1-flash`，不打印 key）；不自动重试、不换供应商。

阶段一硬预算：**最多 4 个文本 HTTP 请求 + 最多 0–1 个 Embedding HTTP 请求**；每次发送前检查硬计数器，达到上限立即停止；任何 4xx/5xx/超时记录诊断后停止，不重试。
1. **请求 1（文本）**：非敏感通用问题（如“什么是快速排序”）带 `tools=[search_course_knowledge]` + `tool_choice=auto` + `stream=true`；断言自然语言直答、无 tool_call、0 检索、finish_reason=stop；记录首字/usage/耗时。
2. **请求 2（文本）**：明确要求依据合成教材的短问题带 tools+auto；验证 SSE 是否出现完整 `tool_calls` 分片并最终 `finish_reason=tool_calls`（不解析半截 JSON）。
3. **请求 3（文本）**：将本地合成 `role=tool` 结果按 ID 回传，发第二轮（`tools + tool_choice=none` 或端点等价协议，需以请求 2 观察/文档为准），断言流式正文且不再调用工具；记录实际端点是否接受 `tool_choice=none` 与历史格式。若第 2 步已因端点不支持 tools 失败，则停止，不盲目消耗剩余请求。
4. **请求 4（文本）**：仅当前 3 步完成后剩余，用于确认非思考参数（`thinking={"type":"disabled"}`）或协议兼容性（具体参数依据现有配置与响应）；无必要时不发。
5. **可选 Embedding（≤1 次）**：仅在需要确认真实向量召回（Dijkstra 合成课堂问题）时调用当前 Moark 8B Embedding 1 次，记录连接/TTFB/总耗时/usage；不建索引、不重复调用。
- 预算费用：以供应商实际账单/usage 为准，执行前由用户确认金额上限（不得声称零费用）；只统计上述硬上限内请求，不包含后续路由评估。
- 结束产物：记录每请求 HTTP 状态、是否含 tool_calls、finish_reason、首字/总耗时、usage、是否观测到取消/异常；只有真实完成 tool round-trip 才能标记“实际端点原生工具调用已验证”。

阶段二（需另行审批）：用 `tests/fixtures/auto_rag_routing.jsonl` 做真实路由/回答质量评测。建议先 5 组配对验收，再扩到 ≥30 条分层；固定题集 40 条最坏情况约 ≤80 文本 + ≤40 Embedding 请求（按每条 1–2 文本、至多 1 检索计算），应按分层子集另定硬上限并逐请求计数、不重试；报告 DIRECT 直答率、TOOL_REQUIRED 召回率、OPTIONAL 分开统计、回答正确率、引用精确率、TTFT/总耗时 P50/P95、失败/取消率、每请求实际文本+embedding 次数与 token/费用。初始验收目标：明确通用集直答 ≥90%、明确资料集调用检索 ≥95%、strict/权限关键测试 100%；**这些是待验证目标，不是本轮已达成事实**。

## 3. 本轮未执行 / 不可宣称事项

- 真实付费 API 调用次数 = **0**，真实端点兼容性 = **未验证**，真实路由准确率 = **未验证**，真实性能/费用 = **未测量**。
- Mock 基准不能替代生产实测；所有 mock 数字与模拟延迟已在本报告明确标注。
