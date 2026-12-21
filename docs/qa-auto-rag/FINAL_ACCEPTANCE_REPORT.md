# 最终验收报告（FINAL_ACCEPTANCE_REPORT）

日期：2026-12-20
范围：按用户要求控制耗时，阶段一完整做真实协议验证；阶段二缩减为 12 条代表性真实路由样本（非 30/40 条）；阶段三缩减为 2 类问题 A/B/C 小样本配对；阶段四做真实本地取消/资源释放与并行负载观察；阶段五修复真实暴露的 2 个宿主路由缺陷；**仍有 1 个质量阻断缺陷与 1 个瞬时可靠性问题未解决**。

## 1. 验收结论（明确）

**不建议现在开启生产 `XUEYA_QA_AUTO_RAG=1`。** 基础协议、非思考/思考兼容、工具往返、直接问答调用计数和本地取消已真实验证通过；但真实路由样本 r20 暴露“引用来源不支持答案结论”的严重质量缺陷，r04 在并行负载下出现一次 `AI_GENERATION_FAILED`，且路由评估样本量（12）未达原计划（≥30），性能样本 n=1/4 且 RAG 路径未显示稳定优势。因此当前状态是：**实现可交付、真实协议已验证、质量/性能验收未完全通过，等待后续修复与复测后再决定上线**。

## 2. 各项验收结果

| 项目 | 结果 | 依据 |
|---|---|---|
| 真实端点原生 Function Calling / tools+auto | **通过** | 2 次真实往返；tool_calls + tool result + 第二轮引用成功 |
| tool_choice=none 与工具历史 | **通过** | 真实端点接受 `tools + tool_choice=none` + assistant tool_calls + role=tool；无再次工具调用 |
| 流式 tool_calls 分片解析 | **通过** | 真实 SSE 24 个 tool delta 帧，聚合参数完整 |
| tool_call_id / 参数 / 结果回传 | **通过** | provider 与 raw 双路径验证；ledger succeeded/usage reported |
| 多轮上下文 | **通过** | 两轮真实请求正确继承“数据结构考试” |
| 思考/非思考模式 | **通过（有差异）** | thinking enabled 产生 reasoning_content/tokens；非思考无 reasoning；两者中文回答正常 |
| Token 统计/异常/取消 | **部分通过** | usage/cached/reasoning/list_cost 返回；AI_TRUNCATED 映射正确；本地取消释放资源与槽位，但上游停止不可确认 |
| 真实模型自主路由（缩减 12 条） | **未完全通过** | 修复 2 个宿主误判；明确资料 3/3 触发工具；但 r20 引用不支持、r04 瞬时失败、r11 过度检索；样本不足 30 |
| 严格模式安全 | **通过（成本待优化）** | r24 strict fail-closed、无来源；真实检索过宽导致多 1 次严格模型调用 |
| 权限/越权安全 | **通过** | r36 拒绝越权；无跨账号来源；mock 权限隔离回归通过 |
| 性能对比 A/B/C | **部分通过** | 通用：B 直答 7.57s/TTFT 6.80s vs A 16.27s/15.41s，1 文本 0 RAG 0 Embedding，接近 C 基线 7.22s；资料：B 17.96s（冷）/26.30s（重复）不快于 A 20.00s，token 更高；C 最快但无资料依据 |
| 缓存暖态 | **未验证** | 默认 query cache 未启用，重复请求 queryCacheHits=0 |
| 真实并发/稳定性 | **未完全通过** | 并行跑真实评测时 r04 瞬时失败、r31 指南 46.1s；无规范 N=1/2/4 吞吐/资源释放压测 |
| 浏览器真实模型验收 | **未执行（沿用 mock 验收）** | 前轮真实浏览器 mock 验收 ok=true；本轮未再跑真实模型浏览器，遵守缩减测试量要求 |
| 离线回归 | **通过（定向）** | 修改后 111 passed（qa_refactor_acceptance/final_acceptance_fixes/auto_rag/routing）+ 新增 routing 9 passed；全量 1430 项在修改前 1427 passed/3 skipped；修改后未重跑全量 |

## 3. 真实调用与成本控制记录

- 协议阶段成功记录 usage 的约 11 次文本请求：约 10,509 prompt + 924 completion tokens，`opencode.list_cost` 合计约 $0.00136（另有 1 次取消无 usage、若干早期诊断/失败请求未完整入账；非账单金额）。
- 路由阶段：12 个请求合计 14 文本调用 + 6 检索 + 6 Embedding；17,114 prompt / 4,236 output tokens（成功 timing 合计）。
- 基准阶段：A/B 应用路径 8 文本 + 5 检索 + 5 Embedding；9,215 prompt / 978 output tokens（app timing 合计，不含 embedding token）；C 基线 2 请求 65 prompt / 91 completion，`opencode.list_cost` 约 $0.000064。
- 所有真实调用均在隔离临时数据目录执行；未使用生产 DB、未改 `.env`/凭据/服务、未重启生产、未 commit/push/deploy。费用以供应商最终账单为准；无自动重试（仅测试脚本层未见重放；provider 零自动重试策略未变）。

## 4. 上线建议与条件

1. **当前生产保持 `XUEYA_QA_AUTO_RAG=0`**（默认值；真实 `.env` 未写入该变量），继续使用原有强制 RAG 路径。
2. 必须先修复 ISSUE-1（引用来源与结论不一致）并复测 r20 同类栈/队列、Dijkstra、哈希问题；修复后重跑 ≥30 条固定路由集（含 DIRECT/TOOL_REQUIRED/OPTIONAL/STRICT/PLATFORM/SECURITY），达到明确通用直答率与资料检索触发率目标后再评估上线。
3. 单独复测 r04 瞬时 `AI_GENERATION_FAILED`，建议在真实负载下记录 provider 错误类型与取消/连接释放；同时排查系统指南/Embedding 46s 延迟与缓存开关（`XUEYA_EMBEDDING_QUERY_CACHE`、快照/连接复用）真实收益。
4. 若后续用户批准上线：在隔离环境（临时 DB/测试账号）先以 `XUEYA_QA_AUTO_RAG=0` 部署代码并回归；维护窗口内设 `XUEYA_QA_AUTO_RAG=1` 灰度，观察失败率、首字/TTFT、取消、引用正确率、token/费用与内存；发现异常立即改回 `0` 并重启，回滚无需数据迁移（详见 `ROLLBACK.md`）。
5. 风险说明：真实 RAG 问题可能比旧单轮多一次模型往返，首字可能更慢；Embedding 真实延迟 8–15s 是当前瓶颈之一；模型自主判断可能在可选问题过度检索；引用支持度校验目前弱于“来源存在/版本有效”，需要后续增强。上线不得以关闭证据校验/降级安全为代价。
