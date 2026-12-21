# 回归与安全测试报告（performance-optimization/REGRESSION_REPORT.md）

## 1. 测试环境与原则

- 隔离测试均通过 scripts.check_isolated（清空外部凭据环境、阻断外网/允许 loopback）；模型/Embedding 用 MockTransport 或 FakeEmbedding；临时 SQLite 在 tmp_path/临时目录，不读写生产 .xueya-data；未调用任何真实付费 API；未重启生产、未改生产配置/数据；未 commit/push。
- 生产 health 只读检查：仍为 ok=true、engine=deepseek、model=deepseek-v4.1-flash、instanceId=3bc48a40-d431-4b2f-ac82-9443492ff3f0（未变化）。
- 证据文件在 performance-optimization/evidence/：new-tests.log、integration-tests.log、targeted-regression-off.log、frontend-tests.log、full-pytest.log（全量）。

## 2. 新增测试（performance optimization）

- tests/python/test_performance_optimization.py：9 passed（evidence/new-tests.log）
  - snapshot 等价与失效（源删除后不再返回、版本失效重建）；
  - snapshot 热命中与无 embedding/lexical 降级保持；
  - 并行 lexical/embedding 路径；
  - Embedding 查询缓存（同 key 二次调用只 1 次 mock、不同文本/用户不命中、5 并发 single-flight 只计算 1 次、错误不由调用者取消影响其他等待者；返回维度/有限值校验）；
  - HTTP client reuse（2 次调用只建 1 个 AsyncClient）；
  - Resources 文本预留槽位（3 非文本 + 1 文本满额、非文本不能占保留槽、释放恢复、无预留原行为）；
  - EvidenceVersionGuard 写后 token 变化与 refresh；
  - 小涯真增量：首 content 在 provider 仍被 gate 阻塞时到达；结束后第二段；错误后 partial 不重试；
  - 首帧 timing gate（同上证明）。
- tests/python/test_qa_refactor_acceptance.py 追加 2 个集成测试（2 passed，evidence/integration-tests.log）：
  - test_perf_flags_snapshot_parallel_evidence_and_stale_guard：开启 snapshot+parallel+evidence fastpath；真实上传/解析后的来源检索成功，复问 snapshot hit；在模型请求期间删除来源后 answerStatus=stale、reason=STALE_EVIDENCE、未发布旧正文；证明 opt-in 路径与安全回退；
  - test_perf_companion_stream_route_and_json_compat：/companion/stream 返回 text/event-stream，≥2 个 content 增量 + done；provider.calls=1 无重复完整生成；旧 /companion/chat JSON 契约仍返回相同回答。
- 前端回归：scripts/test.js --frontend → **110 passed / 0 failed**（evidence/frontend-tests.log；含 qa-frontend 对 askCompanion 仍包含 page:location.hash 的断言）。

## 3. 既有后端回归（flags 默认 off 的兼容路径）

- 定向：tests/python/test_rag.py、test_rag_general_fallback.py、test_chat_answer_boundary.py、test_chat_experience.py、test_agent_p0.py、test_general_chat_format.py → **141 passed / 2 skipped**（evidence/targeted-regression-off.log）。覆盖检索/引用/fallback/严格边界/聊天流式/延迟测试。
- 全量后端：见 evidence/full-pytest.log（命令：.venv\Scripts\python.exe -u -m scripts.check_isolated pytest -q --tb=short -rf）；结果在本文件末尾追加。未运行声称通过前为空。

## 4. 功能与安全回归核对

| 要求 | 验证/现状 |
| --- | --- |
| 现有问答模式（增强/strict/联网/Planner/固定学习/fallback） | 开关默认 off 时旧实现保留（_search_uncached、原 policy_stream 每 chunk 校验、原 companion JSON）；全量回归结果见第 3/5 节；strict review、Prompt、输出限制、模型选择未改 |
| 检索质量/排序/阈值/引用 | 合成基准 frozen IDs/scores 完全一致（4 条）；snapshot 等价单测；原 lexical/exact/fuse/preserve/compress 函数未改；token/权限依赖原 sources；未扩大 scope、未跨用户缓存 |
| 权限隔离 | snapshot key 含 user/course/identity；查询缓存 key 含 user/course/identity/实际发送文本；无跨用户私有复用；原有鉴权中间件不变；隔离测试与既有权限测试（全量）继续运行 |
| 资料上传/修改/删除/撤权失效 | snapshot token 覆盖所有 document/source/artifact/vector 版本/updated_at 及 course version，任何 repo.put/删除/索引/课程迁移使 token 改变；删除单测+集成 stale 测试通过；构建前后 token 变化重试；请求内 await 后复核/回退旧路径 |
| 严格模式/审核/证据标准 | 未删除 evidence review、claims/prose 审核、answer cache 规则、引用清洗；evidence fast path 仅跳过未变化时的重复 full check，任何 token 改变走原完整 evidence_current，最终发布原复核保留；stale 集成通过 |
| Embedding 查询缓存正确性 | 成功且维度/有限值校验才入缓存；错误/取消不缓存；TTL/容量；单键 single-flight；多用户/文本不误命中；命中不占外部 API 槽（在 post 前返回）；无持久化原文 |
| 并发/资源/取消 | Resources 预留槽位单测通过；release 幂等；无新锁顺序；原有 asyncio timeout/FIFO/取消清理代码保留；未增加自动重试或默认并发；N=1/2/4 全链路压力与事件循环 lag 未完成 |
| 小涯旧客户端兼容 | 旧 /companion/chat 保持；SSE 为新增路径；前端先 SSE，404/非 SSE 回退 JSON；partial 不重生成；系统指南缓冲后发送 |
| 生产数据与工作区 | 未写生产 DB/用户资料，未重启生产；未 commit/push/部署；未执行 reset/clean/checkout/stash；仅增量修改与新增文件；既有 171 个 modified 用户改动保留（修改数量不变，新增本次文件） |

## 5. 全量回归结果

- 命令：.venv\\Scripts\\python.exe -u -m scripts.check_isolated pytest -q --tb=short -rf（隔离 guard，环境变量凭据清空；flags 默认 off）
- 结果：**1357 passed, 7 skipped, 0 failed in 617.19s (0:10:17)**（performance-optimization/evidence/full-pytest.log；完整日志）
- 样本包含：既有全部 tests/python + tests_python；新增 tests/python/test_performance_optimization.py 9 项；追加的集成 perf 2 项（flags on）；旧 flags off 行为保持通过。
- 未做/限制：未在 flags on 下把全部 1357 项再跑一遍（仅新增 11 项与新增集成在 flags on/隔离测试验证）；未做真实外部 API 配对、真实浏览器首屏、N=1/2/4 全链路并发压测；这些列为未验证/未完成，不宣称通过。
- 最终生产只读检查：/api/health ok=true, engine=deepseek, model=deepseek-v4.1-flash, instanceId 与审计基线一致；本次未重启/修改生产配置或数据库。
