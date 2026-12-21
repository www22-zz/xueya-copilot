# 性能优化进度（performance-optimization/PROGRESS.md）

开始：2026-12-20 01:00 +08:00；工作区 HEAD e38871dc5009e6e579c282c957f9165ac3801540，branch codex/fix-learning-load-acceptance。未执行 git reset/clean/checkout/stash/commit/push/部署；生产 4173 未重启、未写生产数据库/配置。

## 阶段 0：建立可复现基准与观测 — 已完成

- 新增隔离基准 performance-optimization/bench/benchmark_retrieval.py：临时目录 SQLite 合成语料（8 篇文档、696 来源、519 向量/4096 维；无外网、无真实模型/embedding），FakeEmbedding 是确定性 query 向量；支持 before/after 标签、samples、embedding-delay、DB 调用计数、冻结结果 ID/分数、P50/P95；JSON 输出到 performance-optimization/evidence/。
- 基线（未优化，flags off）：before-fair（裸机同轮）hot P50 2427.22ms / P95 2461.16ms / DB 1235 次；before-delay0.3 hot P50 2742.68ms；首次 before 运行（6669ms）处于残留负载，仅留存 artifact 不用于主对比。历史真实审计 7-9s/4-9s/22-31s 单列，不混入基准。
- 观测落点：检索阶段（sources/lexical/vector/exact/candidate/compress）以 wall time、DB 查询计数、外部调用计数测量；请求时序/模型/流式证据以既有 run timings + ledger；隔离测试用计数/超时/mock transport 验证；未做生产进程内注入。
- 阶段门：基准可重复；优化前冻结结果保存；历史真实数据不混入新基准。通过。

## 阶段 1：课程检索内存化与去重 — 已实现并测试，默认开关关闭

- 新增 backend/xueya/corpus_cache.py：CorpusSnapshotCache（按 user/course/embedding identity 分键的 LRU；版本 token=entities(document/source/artifact/vector) 的 count/sum(version)/max(updated_at) + courses.version；每次使用前校验，写/删/上传/索引变更自动失效；构建前后 token 变化则丢弃重建；构建/命中计数；容量按条目和向量字节限制；不持久化）。
- RagService 增加 configure_optimization(snapshot_cache=, parallel_retrieval=)、snapshot_stats()、_search_cached()；旧路径保留为 _search_uncached()（开关关闭时完全走旧实现）。缓存路径在 token 复核通过且 await 无变化后复用 snapshot sources，避免候选重读与逐向量 JSON/normalize；若请求中版本变化，重试/回退旧安全路径。
- 保持 exact/fuse/preserve/compress 顺序、阈值、RRF、引用与降级 warnings；未换模型/维度/top-k/向量库。
- 测试：tests/python/test_performance_optimization.py::test_snapshot_equivalent_and_invalidates、test_snapshot_cache_reuses_vectors_and_supports_no_embedding、test_parallel_overlaps_lexical_and_embedding；集成 test_perf_flags_*；全部通过（见 REGRESSION_REPORT）。
- 基准：before-fair vs after（相同 harness，20 样本）：hot P50 2427.22→509.35ms（-79.0%），P95 2461.16→516.26ms，DB 调用 1235→4，frozen IDs/scores 完全一致；cold 2517.77→2640.06ms（首次构建略升 4.9%）。见 BENCHMARK_REPORT。
- 阶段门：热态无全量向量读取（只读基准/DB 调用计数验证）；结果 ID/排序/分数一致；删除失效通过；默认 off 兼容。通过（真实生产 4~6s 差额仍属未验证项，不宣称）。

## 阶段 2：Embedding 客户端与查询缓存 — 已实现并测试，默认关闭

- backend/xueya/embedding_cache.py：EmbeddingQueryCache（有界 OrderedDict、TTL、scope user/course/identity/实际发送文本/CACHE_VERSION 的哈希键、仅缓存成功且维度/有限性/归一化校验通过的向量、错误不缓存、同键 single-flight + shield（调用者取消不取消其他等待者）、命中在 ApiClient.invoke 获取 API 槽之前）。
- backend/xueya/rag_api.py：ApiClient 增加 reuse_http、持久 httpx.AsyncClient、按 event loop 隔离、aclose()；_client() 复用；原有 timeout/鉴权/账本/释放不变；rag_moark.QwenEmbeddingProvider 与 base EmbeddingProvider 接入 query cache；rag_http.configured_service/install_rag 读取配置并在 lifespan 关闭 provider HTTP client。
- 测试：test_embedding_query_cache_hits_singleflight_and_isolation、test_embedding_connection_reuse_client_count；验证同 key 重复只调用 mock 一次、不同文本/用户不误命中、single-flight 5 并发只计算一次、连接客户端复用（_new_http_client 计数=1）。真实连接复用收益未做真实外网测量（需授权）。
- 阶段门：同键重复不外呼；不同模型/用户/改写文本不误命中；异常不缓存；关闭可释放；通过（测试为隔离 mock）。真实网络收益未验证。

## 阶段 3：检索并行化 — 已实现并测试，默认关闭

- RagService._search_cached 在 eligibility 确认、向量可用的前提下，将纯 lexical 提交到有界线程池 SEARCH_EXECUTOR（max_workers=2），同时 await 外部 embedding；然后用 exact 打分并 fuse。保留向量失败 lexical 降级、无 eligible 不调用 embedding、取消向线程 future 传播、无外部 API 抢占。开关 retrieval_parallel 独立于 snapshot 开关（但仅 cached 路径启用）。
- 测试：test_parallel_overlaps_lexical_and_embedding、集成 flags 测试；delay 实验见 BENCHMARK_REPORT。
- 阶段门：mock 延迟显示重叠；结果一致；取消/异常/降级路径在现有 tests/python/test_rag.py 等 141 项通过（flags off）+ flags on 集成通过。通过（精确事件循环 lag 生产数据未测）。

## 阶段 4：证据校验优化 — 已实现并测试，默认关闭

- backend/xueya/corpus_cache.py EvidenceVersionGuard：基于 evidence_scope_token（entities document/source/artifact/vector + courses.version）对当前 scope 与各来源 scopeOrigin/public origin 捕获 token；每 content chunk 先 O(来源数) 版本检查；token 未变短路原 evidence_current 全量复核；token 变化时回退原始 evidence_current 完整校验，通过则刷新 guard；最终发布前原最终 evidence_current 校验保留不动。
- agent.py policy_stream：仅 evidence_version_fastpath 开启且 stored/course_sources 时启用 guard；flag off 完全保持原逐 chunk 全量 evidence_current。
- 测试：test_evidence_guard_detects_writes；集成 test_perf_flags_snapshot_parallel_evidence_and_stale_guard（流中删除来源 → answerStatus=stale、reason=STALE_EVIDENCE、不发布旧正文）；原严格/失效回归 tests/python/test_rag.py、test_chat_answer_boundary.py、test_agent_p0.py 等 141 passed/2 skipped。每 chunk 实际调用计数/耗时未单独在生产测量，报告如实披露。
- 阶段门：流中删除/权限证据失效测试通过；最终校验未删除；严格 review 未改。通过。

## 阶段 5：API 并发与超时 — 已实现预留槽位，默认关闭；60s 长流问题记录未改

- resources.py：Resources(api_slots, reserved_text_slots) 支持总并发上限 + 非文本（embedding/ocr/rerank）不得占用全部槽位；文本请求 acquire_wait(..., purpose="text")；release 同时恢复 _active_nontext 并唤醒等待者；无持有 A 槽等待 B 槽；老接口默认 purpose='other' 且 reserved=0 时行为不变。app.py/cli.py 按 config.text_reserved_slots 配置。
- 测试：test_resources_reserved_text_slots_and_release；并发/取消/超时基础逻辑沿用原 tests（141 项通过）；未增加自动重试/未增大默认并发/未改变 timeout。
- 阶段门：预留槽位单测通过；未实测 N=1/2/4 全链路 mock 压测（仅单测/原资源测试），已在报告列为未完成验证项；60s vs 80.7s 长流超时未确认，未改原 timeout，避免误伤长回答。

## 阶段 6：小涯 SSE 与前端体验 — 已实现并测试，前端在旧后端自动降级 JSON

- backend/xueya/companion_stream.py（新）：companion_stream_events；一般问题逐 provider.stream 事件转发 content/reasoning，真实增量，结束后 sanitize 并 done reply；失败前无正文返回 unavailable done（不重试），已有正文后错误返回 error(partial=true) 不二次生成；系统指南保留 GuideKnowledge/source 清洗缓冲后以验证 content + done 发送。
- companion_api.py：新增 POST /api/learning/space/companion/stream（与旧 /companion/chat 并存；同 auth/参数/清洗）；SSE no-store 头；aclosing 释放 provider 流。
- frontend/js/app.js：askCompanion 优先 SSE（XueyaSSE.readSSE），逐 content 调 onUpdate 立即显示；done 走 mapCompanionReply；404/非 SSE 时回退原 JSON /companion/chat；partial 保留已收文本不重生成；旧接口完全保留。未伪流式。
- 测试：test_companion_stream_true_delta_and_partial_error、test_companion_stream_first_frame_before_generation_finishes（首帧到达时 provider 仍被 gate 阻塞）；集成 test_perf_companion_stream_route_and_json_compat（SSE >=2 content + done；旧 JSON reply 相同）；前端 scripts/test.js --frontend 110 passed。真实浏览器 DOM 首屏/移动端回归未做（已有前端 110 通过 + 代码级验证；报告标明未测）。
- 阶段门：旧 JSON 客户端兼容通过；首正文在 mock 完成前可见通过（异步 unit gate）；无重复答案（provider.calls==1）；系统指南缓冲符合规范允许；移动端/真实浏览器未验证。

## 阶段 7：完整回归与最终交付 — 已完成

- 新优化单测 9 passed；flags-on 集成测试 2 passed；flags off 定向后端（RAG/chat/fallback/strict）141 passed/2 skipped；前端 scripts/test.js --frontend 110 passed。
- **全量后端回归（flags off，隔离 guard）：1357 passed / 7 skipped / 0 failed（617.19s）**，见 evidence/full-pytest.log；包含新增 9 单测与 2 集成测试。
- 基准：before-fair vs after 20 样本（hot P50 2427.22→509.35ms、P95 2461.16→516.26ms、DB 1235→4、frozen 一致）；delay 0.3s 重叠实验；查询缓存/连接复用/SSE/stale 集成验证均记录。
- 交付文件已生成：PROGRESS.md、IMPLEMENTATION_REPORT.md、BENCHMARK_REPORT.md、REGRESSION_REPORT.md、ROLLBACK.md。
- 未完成/未验证（已在报告明确）：真实外部 API 配对与生产端到端提速（未授权、未重启生产）；真实浏览器首屏 DOM/移动端；N=1/2/4 全链路隔离压力与 event loop lag；生产 60s/80.7s 超时差异；每 chunk 实际成本数值。未调用真实付费 API。
- 最终检查：生产 health 仍为 ok=true, engine=deepseek, model=deepseek-v4.1-flash、instanceId 3bc48a40-d431-4b2f-ac82-9443492ff3f0；未重启服务、未改生产 DB/配置；未 commit/push/部署。


## 最终验收（2026-12-20）
- 主优化开启（snapshot+parallel+embedding_query_cache+connection_reuse）完整后端回归：1358 passed / 7 skipped（635.70s），见 evidence/full-pytest-flags-on.log。
- 独立回归：evidence-only 79 passed / 2 skipped；reserved-only 58 passed；组合定向 15 passed；flags-off 全量 1357 passed / 7 skipped；前端 110 passed。
- 内存：修正 list 向量容量统计（16.97MB→69.4MB/快照；tracemalloc 66.23MB）；RSS 104.68→427.62MB（1 课程）、748.98MB（2 课程同存）；LRU 淘汰后 499.75MB（分配器不立即归还）；默认容量收紧为 1 条/128MB。
- 预热：有界单并发只读 SQLite 线程构建，同 scope 去重、不调用 Embedding、版本变化丢弃；bootstrap/workspace 触发；单测+主 flags 全量通过。
- 等价性：13 用例（多课/多问/追问/公开/过滤/无向量/更新/vector）全部一致。
- 证据 fastpath：token 对权限 meta 变更不敏感且 guard 68ms vs full 1ms；保持默认关闭并建议 persistence scope_revision。
- 并发：N=1/2/4 检索+embedding mock：throughput 1.94/2.11/2.16 req/s，lag p95 386.88/442.76/1011.82ms；未做完整模型问答并发；预留槽位压力 6 acquired/1 busy/无泄漏，生产暂不启用。
- 浏览器：Playwright 隔离应用只到首页；主界面未初始化（#chatInput 超时/资料问答链接缺失），未通过，未声称通过；需正式环境或补全隔离前端后复测。
- 交付：performance-optimization/FINAL_ACCEPTANCE_REPORT.md。生产未重启/未启用、未调用真实 API、未 commit/push。


## 上线前最后验证（2026-12-20 13:19 +08:00）
- 已完整阅读 FINAL_ACCEPTANCE_REPORT.md；证据 fastpath 保持关闭，未实施新数据库 revision；文本预留槽位保持 0。
- 修复隔离 Playwright：创建本地账号+cookie、账号 owner 资料迁移、真实 UI 初始化；原因为未配置账号导致 account.js gate 阻塞 app.js。
- 浏览器实测：主助手首字 1147.7ms（mock 完成前，1.2s 等待中）、引用 chip=1且[9]不泄漏、无重复 call=1、异常回退通过；小涯首字 134ms（完成前）、[9]清洗通过、call=1、JSON 兼容 200；移动端输入可见、无 pageerror。取消 UI 已停止但 fake provider 取消计数=0（底层未证实）；课程切换选择器未找到（未通过）。详见 evidence/browser-acceptance.json。
- 四项优化配置不变；生产只读内存 RSS 45MB/private 94MB；主机空闲 13894MB；单快照 RSS +323MB、默认 1/128MB；两课程手动 8/256MB=749MB。
- NumPy 可行性：.venv 无依赖（未安装）；外部 anaconda numpy2.3.5 实验：list exact 212.97ms、float64 matvec 4.77ms/16.97MB、float32 2.81ms/8.49MB；本样本排序一致，float32 临界风险仍需边界回归；本轮不切换。
- 真实 API 5 配对方案已准备：上限 10 文本+10 Embedding，0 实际调用/0 费用；需单独授权。
- 交付：performance-optimization/RELEASE_READINESS_REPORT.md；生产未重启/未改配置/数据/未 commit。
