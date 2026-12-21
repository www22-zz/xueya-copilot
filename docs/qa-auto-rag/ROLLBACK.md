# 按需 RAG 工具调用：回滚说明（ROLLBACK）

日期：2026-12-20（含真实验收后更新）

## 0. 真实验收后的当前建议与上线步骤

- 真实端点协议（tools/tool_choice/分片/tool_call_id/thinking/usage）已验证，但真实路由样本发现 **引用来源与结论不一致（r20）**、并行负载一次 `AI_GENERATION_FAILED`（r04）、RAG 路径相对旧架构未见稳定加速等问题（详见 `FINAL_ACCEPTANCE_REPORT.md`、`FIX_REPORT.md`）。
- **当前生产保持 `XUEYA_QA_AUTO_RAG=0`（默认关闭）**；本轮未改真实 `.env`、生产数据库、凭据或服务，未重启正式服务，未 commit/push/deploy。
- 只有 ISSUE-1/ISSUE-2 修复并完成 ≥30 条真实路由复评、用户明确批准维护窗口后，才考虑：
  1. 隔离测试环境验证 `XUEYA_QA_AUTO_RAG=0` 部署无回归；
  2. 维护窗口将生产配置设为 `XUEYA_QA_AUTO_RAG=1`（仅限已验证支持 tools 的 `DeepSeekProvider` 文本端点）并重启；
  3. 灰度观察失败率、TTFT/总耗时、取消、引用准确率、token/费用、RSS；异常立即改回 `0` 重启，无数据库迁移。

## 1. 最直接回滚（推荐，无需改代码/数据）

1. 保持或恢复环境变量：`XUEYA_QA_AUTO_RAG=0`（默认即为 0；`.env.example` 模板也为 0）。
2. 按运维授权流程重启学涯服务进程使配置生效（本轮未重启生产；生产当前默认仍为旧行为，因为 `.env` 未设置该变量）。
3. 无需数据库迁移或数据回滚：本次未新增/修改数据库 schema，未修改生产数据；运行期新增的 `autoRag` 字段是 done 响应中的可选附加字段，旧客户端忽略即可。
4. 回滚后行为：`policy_stream` 走原 `_retrieve_full` 预检索 + augmented/strict 路径；小涯走原 `_general_stream`/`_general_reply`；`/api/ai*` 本来未改；provider 仅在调用方传 `tools` 时发送工具参数（flag off 不传）。
5. 进程内缓存（快照/查询向量缓存）全部可丢弃，回滚无需清理；不涉及数据库 schema 或生产配置/密钥。

## 2. 仅关闭单个入口/单类请求

- 旧安全路径自然保留：
  - 用户 `sourcePolicy=strict` → 原 `_strict_stream` fail-closed。
  - `scopeKind=explicit` 或实际收窄 `documentIds`/`context.library` → 原路径。
  - `webSearch=true` → 原课程+联网路径。
  - 系统指南 / 固定学习数据 / 队列规则计算 / Planner → 原路径。
- 回退到旧行为的最粗粒度开关就是 `XUEYA_QA_AUTO_RAG=0`；本实现没有自动静默切换到工具/旧路径的隐式逻辑，也没有自动付费重试（`tools` 端点不支持时直接返回 unavailable，便于诊断）。

## 3. 代码级回滚（仅在需要撤回代码且经用户授权时）

**禁止 `git reset --hard`、`git clean`、`git checkout -- .` 或以 GitHub main 覆盖**：工作区包含 DSH 之前的未提交修复/新增文件，必须保留。

本轮新增/修改文件清单（可与 `git diff`/`git status` 核对）：

修改（均为在 DSH 改动基础上的增量）：
- `backend/xueya/provider.py`（tools/tool_choice、tool_calls 聚合、check_finish 扩展）
- `backend/xueya/config.py`（qa_auto_rag 配置）
- `backend/xueya/agent.py`（workflow 候选、_retrieve_full query 参数、自动编排 `_auto_rag_eligible/_auto_rag_precheck/_auto_rag_stream`、policy_stream 分支、workflow finally 取消标记）
- `backend/xueya/qa_latency.py`（遥测字段/activeStage）
- `backend/xueya/companion_api.py`（_general_reply 自动分支）
- `frontend/js/app.js`（小涯 workflow reset/progress 处理）
- `frontend/js/services/chat-service.js`（小涯 augmented-rag 标签）
- `frontend/js/study-companion.js`（来源折叠标题“参考资料依据”）
- `.env.example`（XUEYA_QA_AUTO_RAG=0 注释）

新增：
- `backend/xueya/auto_rag.py`
- `backend/xueya/companion_stream.py`（DSH 交接时已是未跟踪新增文件；本轮扩展了小涯自动工具事件）
- `tests/python/test_qa_auto_rag*.py`、`tests/fixtures/auto_rag_routing.jsonl`、`tests/unit/qa-auto-rag.test.js`
- `scripts/check_auto_rag_browser.py`、`scripts/bench_qa_auto_rag.py`
- `docs/qa-auto-rag/*`（报告与 evidence）

回滚建议：
- 若只需回退本轮工具功能，将 `XUEYA_QA_AUTO_RAG=0` 即可；不必回退源码。
- 若必须移除源码：在保留 DSH 其它改动前提下，仅对上述本轮增量做定向反向 patch（或手工移除 `auto_rag.py` 与相关分支/字段），完成后运行：
  - `.venv\Scripts\python.exe -m pytest -q tests/python/test_qa_refactor_acceptance.py tests/python/test_rag_general_fallback.py tests/python/test_agent_p0.py tests_python/test_companion_api.py`
  - `node scripts/test.js --frontend`
  确认 DSH 的 P0 gate、strict fail-closed、前端失败无 sources、旧 SSE/JSON 契约与 companion 测试仍通过。
- `backend/xueya/companion_stream.py` 是 DSH 交接时的未跟踪文件，不能删除（小涯 SSE 依赖它）；仅回退本轮新增的 `companion_auto_eligible/companion_auto_events` 分支及调用即可。

## 4. 回滚后验证

- `/api/health`：`ok=true`，确认进程配置 `XUEYA_QA_AUTO_RAG=0`。
- 发送普通通用问题：请求 JSON 不应包含 `tools`/`tool_choice`；旧路径按原逻辑可能检索（RAG 调用 1 次）。
- 发送 strict 无证据问题：仍 fail-closed、0 模型调用。
- 小涯 `/api/learning/space/companion/chat` / `/stream` 与旧 JSON 契约保持 200/ok。
