# 真实 API 兼容性验收报告（REAL_API_ACCEPTANCE）

日期：2026-12-20
环境：学涯当前 `.env` 实际配置端点 `https://opencode.ai/inference/go/openai/v1`、模型 `deepseek-v4.1-flash`（OpenCode Go 中转，OpenAI-compatible Chat Completions，带 `x-opencode-session`），Embedding `moark-qwen / Qwen3-VL-Embedding-8B / 4096`。隔离临时 Platform/SQLite，真实调用；未修改生产配置/DB，未重启生产服务，未 commit/push。密钥未写入日志或报告。

## 1. 探测结果总表

| 探测 | HTTP | 耗时 / TTFT | Token (prompt/completion) | 结果 |
|---|---:|---:|---:|---|
| 非思考 + `tools` + `tool_choice=auto`（通用问题） | 200 | 3598ms / 首正文 2352ms | 989 / 168 | 直接回答，无 tool_calls，finish=stop；`list_cost=0.00024915` |
| 非思考 tool_calls 分片检测 | 200 | 3206ms / 首个 tool delta 3023ms | 1009 / 57 | **24 个 tool delta 帧**，arguments 分 24 段（`[0,2,5,3,1,...]`）聚合为完整 `{"query": ...}`；finish=tool_calls；`list_cost=0.00005766` |
| 非思考工具往返（2 请求） | 200 / 200 | round1 2124ms → tool_calls；round2 2300ms / 首正文 1930ms | 1009/50（cache_read=870）+ 792/60 | round1 生成 `call_00_...` + query；round2 以 assistant tool_calls + `role=tool` + 匹配 `tool_call_id` + `tools + tool_choice=none` 成功；回答正确引用 `[1]`，无再次工具调用；费用合计 `0.00020826` |
| 思考模式直接回答（`thinking={"type":"enabled"}` + tools auto） | 200 | 3996ms / 首 reasoning 2046ms / 首正文 2289ms | 1014 / 317（reasoning_tokens=27） | 返回 `reasoning_content` 98 字符 + 正文；finish=stop；费用 `0.0003423` |
| 思考模式工具往返（2 请求） | 200 / 200 | round1 2123ms → tool_calls；round2 3020ms / 首正文 2522ms | 1034/54（cache_read=870）+ 821/67 | 端点接受 `thinking=enabled` + tools 历史 + `tool_choice=none`；本样本工具决策轮未产出 reasoning_content（reasoning_tokens=0），第二轮正常引用 `[1]`；费用 `0.00022296` |
| 多轮上下文继承（2 请求） | 200 / 200 | 2871ms + 2726ms / 首正文 2864/2676ms | 997/2 + 1027/8 | 第二轮正确回答“数据结构考试”（contextPreserved=true）；费用 `0.00005382` |
| `DeepSeekProvider.stream` 真实集成（2 请求） | 200 / 200 | round1 2515ms tool_calls 事件；round2 2611ms 20 个 content 增量事件 | ledger: 1009/51 + 793/74 | provider 聚合/解析/ledger 状态均 succeeded，`billing_status=reported`；费用 `0.00005406 + 0.00016335` |
| 真实取消（本地） | 流已建立 | 首个 content 2151ms 后取消 | usage 未返回（unknown） | 本地 task 取消成功；平台 active api 槽位归零；ledger status/billing=unknown。**无法从客户端确认上游是否停止生成/计费** |
| 真实长度截断 | 200 | — | 15 / 16 | `max_output_tokens=16` → provider 抛 `AI_TRUNCATED`，ledger status=failed、usage 已记录；费用 `0.00001185` |

原始证据：`docs/qa-auto-rag/evidence/real-*.json`（非思考/思考/多轮/分片/取消/截断/工具往返）。

## 2. 兼容性结论

1. **原生 Function Calling：通过**。实际端点接受 `tools` 与 `tool_choice="auto"`，模型能在明确课程资料请求时发起 `search_course_knowledge`。
2. **tools + tool_choice=auto：通过**；通用问题不带工具调用直接回答。
3. **tool_choice=none：通过**。在携带 assistant `tool_calls` 与 `role=tool` 历史、同时继续发送 `tools` 定义的情况下接受并正常流式回答，未再产生工具调用。
4. **流式 tool_calls 分片解析：通过**。真实 SSE 返回 24 个工具参数分片帧，`DeepSeekProvider` 按 `index` 聚合后得到完整 id/name/arguments；未在分片中途解析 JSON。
5. **工具参数、tool_call_id 与结果回传：通过**。真实端到端两轮链路在内置测试与 raw 探测均成功，回答正确使用 `[1]` 引用。
6. **多轮上下文：通过**。history 携带正常，第二轮能继承前文事实。
7. **思考/非思考兼容性：通过（有观测差异）**。非思考模式正常且更快；thinking enabled 直接回答会产生 `reasoning_content`/reasoning_tokens；本轮工具决策样本未产生 reasoning_content；有 reasoning_content 时需原样回传（provider 已实现，实际真实工具样本未出现需要回传的非空内容）。速度上非思考短问题约 3.6s，thinking 完整长回答约 4.0s（题设/输出长度不同，仅参考）。
8. **Token 统计、异常、取消：部分通过**。usage（含 cached_tokens、reasoning_tokens、opencode.list_cost/allowance）真实返回并入 ledger；`AI_TRUNCATED` 符合预期；取消可释放本地连接/API 槽位（active=0），但**上游是否停止生成不可验证**；取消账本 billing_status=unknown 符合设计。

## 3. 真实调用计数与费用（已记录部分）

- 协议探测阶段成功记录 usage 的文本请求约 11 次（含 provider_tools 2 次），合计约 **10,509 prompt + 924 completion tokens**，`opencode.list_cost` 合计约 **$0.001363**；另有 1 次取消请求无 usage、若干早期诊断/失败脚本请求未完整记录（并非账单总额）。
- 未获得供应商账单级总费用；以上仅为响应中 `opencode.list_cost` 的算术汇总，不能当作最终计费。

## 4. 未覆盖

- 401/429/5xx 真实错误路径未人为触发（避免无意义消耗）；本地 mock 已覆盖错误码映射。
- 上游取消是否真正停止计费需供应商侧观测，客户端无法确认。
- 思考模式工具轮出现非空 `reasoning_content` 再跨工具回传的真实样本未获得（端点在该样本未返回 reasoning）；provider 已按 OpenAI-compatible 规则保留/回传，单元测试覆盖。
