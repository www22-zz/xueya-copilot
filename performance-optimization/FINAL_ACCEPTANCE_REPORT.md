# 最终验收与上线准备报告（performance-optimization/FINAL_ACCEPTANCE_REPORT.md）

日期：2026-12-20（Asia/Shanghai）；依据五份交付报告及本轮最终验收任务。未重启生产、未改生产配置/数据库、未调用真实付费 API、未 commit/push/部署。

## 1. 本轮新增修复与修改文件

- 修复缓存内存统计：corpus_cache.snapshot_memory_bytes 以 sys.getsizeof(list)+len*sys.getsizeof(1.0)，而非 len*8；新增 cached_bytes（来源+向量列表+float+tuple 实际 Python 对象估算）、cached_vector_bytes；LRU 按实际字节淘汰；新增 bytes 统计和构建前/后 token 不变发布。旧 16.97MB accounted 改为约 68.04MB 向量+1.33MB sources=69.4MB 每快照，tracemalloc 实测 66.23MB，误差约 4.8%。
- 安全默认容量：CorpusSnapshotCache 默认 max_entries 由 8 收紧为 1、max_snapshot_bytes 由 192MB 收紧为 128MB；多课程同存压力需显式提高上限（memory_benchmark 中以 8/256MB 测量）。
- 实现有界后台预热：CorpusSnapshotCache.schedule_warm/_warm/_build_readonly；后台任务经 1 并发 semaphore 与 SEARCH_EXECUTOR 有界线程（max_workers=2）构建；read-only SQLite connection mode=ro，不在线程共享 Database 连接；同 scope 并发 schedule 复用同一 task（deduped）；只做 sources/vector eligibility，不调用任何 Embedding；构建前后校验 token，变化丢弃；不发布部分快照；异常/取消释放；只缓存单 scope，由 bootstrap、/api/platform/workspace GET/PUT 触发当前活动课程预热（不扫所有用户/课程）。
- 新增 tests/python/test_performance_optimization.py 中 warm/memory/LRU 测试；新增验收脚本与证据：performance-optimization/acceptance/{flags_plugin.py,equivalence_matrix.py,browser_acceptance.py}、bench/{memory_benchmark.py,concurrency_benchmark.py,evidence_audit.py}、evidence/*.json/log。
- 本轮未修改模型/维度/top-k/Prompt/严格审核/问答模式；生产未启用。

## 2. 优化开启状态的回归结果

| 回归 | 开关/方法 | 结果 |
| --- | --- | --- |
| 全量后端 flags off（基准） | 无插件，旧路径 | 1357 passed / 7 skipped / 0 failed（617.19s） |
| 全量后端主优化开启 | PERF_FLAGS=snapshot,parallel,embedding_cache,connection_reuse（flags_plugin 强制 Config；env 同步）；完整 tests/python+tests_python | **1358 passed / 7 skipped / 0 failed（635.70s）**，log full-pytest-flags-on.log |
| flags-off 定向 | RAG/rag fallback/strict/chat/agent 等 | 141 passed / 2 skipped |
| 证据 fastpath 独立回归 | PERF_FLAGS=evidence；qa_refactor_acceptance + chat_answer_boundary + performance_optimization | **79 passed / 2 skipped**，regression-evidence-only.log |
| 文本预留槽位独立回归 | PERF_FLAGS=reserved；performance_optimization + chat_latency + agent_p0 | **58 passed / 0 skipped**，regression-reserved-only.log |
| 组合开启定向回归 | PERF_FLAGS=snapshot,parallel,embedding_cache,connection_reuse,evidence,reserved；新性能套件 + QA perf 子集 | **15 passed / 48 deselected**，regression-combined-targeted.log |
| 前端回归 | scripts/test.js --frontend | **110 passed / 0 failed**（frontend-tests.log） |
| 新增单测 | 含 warm/memory/LRU/companion gate | 10 passed；集成 flags 2 passed |

说明：主优化全量回归使用 flags_plugin 让直接构造 Config 的测试也开启优化；证据 fastpath 与预留槽位独立/组合做了定向回归，未把 flags-off 全量当作优化证明。没有在 flags 全开下再跑一次全部 1358 项（除主优化全量 + 上述组合定向），已如实列为限制。

## 3. 缓存实际内存

memory_benchmark.py（合成 696 来源/518 可匹配向量/4096 维；Windows 工作集 RSS + tracemalloc）结果 evidence/memory-rss.json：

- RSS before cache build: 104.68 MB。
- 第 1 课程快照后：RSS 427.62 MB（+322.94 MB）；tracemalloc current 66.23 MB / peak 67.49 MB；cache accounting 69,407,543 bytes（vector 68,040,336 + sources 1,333,983 + list 33,224），per snapshot。
- 第 2 课程快照同时缓存（测试容量 8/256MB）：RSS 748.98 MB（相对 before +644.30 MB）；tracemalloc current 132.43 MB；cache accounting 138,815,086 bytes。
- LRU 淘汰至 1 条（第三课程触发）：entries 2→1，evictions→2，tracemalloc current 66.23 MB（释放 Python 对象），RSS 499.75 MB（OS/分配器未立即归还；下降约 249MB）。结论：Python list 统计已修复并接近 tracemalloc；但 RSS 增量显著高于 accounted（首次构建含 JSON/解析临时峰值与 Python 分配器保留），**不能用 accounted 当 RSS**；默认上限收紧为 1 条/128MB 单快照以控制内存。
- 并发/权限/更新失效：warm 测试 dedupe、无 embedding、LRU/失效通过；equivalence 更新测试通过。并发预热目前同 key 去重、同 semaphore，未做多进程/多 event loop 压力；单进程单 loop 为当前架构。

## 4. 后台预热实现与测试

- 实现见第 1 节；触发：bootstrap（页面进入加载活动课程）、/api/platform/workspace GET/PUT（进入/切换/保存课程）；相同 scope 并发预热共享 task；只读连接模式避免共享 SQLite 连接；不调用 Embedding；异常/版本变化不缓存；LRU/容量/权限/回滚保留。
- 测试：test_warmup_is_bounded_deduplicated_no_embedding_and_lru_memory 通过（两次 schedule 同 task、warm.completed=1/builds=1/deduped>=1、embedding.calls=0、accounting≥float 实际值、LRU 淘汰）；集成 flags 测试通过；全量主优化开启 1358 passed 含 warm 逻辑。
- 未实测：真实浏览器内页面切换时的 event loop 阻塞/预热耗时（浏览器测试见第 7 节未完成）；多课程/多用户持续运行 RSS 压力；后台任务随 app shutdown 的完整清理长跑。

## 5. 多问题检索等价性

equivalence_matrix.py（合成 8 篇文档/696 来源/519 向量；mock embedding）13 个用例全部 quality_equal=true，覆盖 private 默认课程 5 问（含追问 rewrite）、第二课程 5 问、document_ids 过滤、section 过滤、无向量文档降级（VECTOR_INDEX_UNAVAILABLE）、删除后更新、vector 模式、ScopeAdapter public library。对比字段：来源 ID 顺序、score（9 位）、quote、start/end、documentId、warnings、status；全部相同。冻结结果与基准也一致。严格模式：其检索复用同一 hybrid 路径；严格审核测试在 flags-on 全量回归及证据-only 79 项中通过；未单独做严格模式等价矩阵（限制）。证据：equivalence-matrix.json。

## 6. 证据版本机制审查与并发压测

- 版本 token=COUNT/SUM(version)/MAX(updated_at)+courses.version。实测：替换来源、同时删除+新增、批量修改、公开文档更新均使 token 变化；权限 meta 变更（meta:audit:permission-revocation-flag）**不改变 token**（遗漏权限/账号变更），且 token 查询为对 1230+ entities 聚合，在本数据集上 guard p50=68.139ms/2 queries，而原 evidence_current（4 个来源）p50=1.03ms/28 queries。结论：当前版本机制既可能遗漏权限撤销，也在实务上比原完整检查慢，无法证明安全且等性能；**XUEYA_EVIDENCE_VERSION_FASTPATH 保持默认关闭，不建议安全开启**。可靠方案：新增持久化单调 scope_revision（每次写入/权限变更同事务递增或用 revisions rowid/触发器；权限账号版本纳入 guard），再做 O(1) 读取；本轮未实施该 schema 变更，避免未经批准扩大范围。
- 每 content chunk 测量见 evidence-audit.json（guard 68ms vs full 1ms）；最终发布原 evidence_current 仍保留；集成 stale 测试通过（删除来源→STALE_EVIDENCE）。
- 并发压测 concurrency_benchmark.py：优化开启（snapshot 暖态+parallel），mock embedding delay=50ms，N=1/2/4 检索+embedding（非完整模型问答）：N=1 4 req wall 2.06s throughput 1.94 req/s，event-loop lag p50 52.69/p95 386.88ms；N=2 8 req wall 3.79s 2.11 req/s，lag p50 260.14/p95 442.76ms；N=4 16 req wall 7.40s 2.16 req/s，lag p50 566.79/p95 1011.82ms；errors=0；embeddingCalls 随请求数+暖态1。预留槽位压力：7 个非文本并发（总4，reserve1）6 acquired/1 API_BUSY，结束后 active=0、nontext=0，无泄漏/死锁；未做完整模型 mock 问答并发、线程池队列长度/取消时延的单独量化（限制）。高事件循环 lag 主要来自快照构建/token 查询和同步 exact/compress（快照命中后仍同步 0.5s），是剩余优化点。

## 7. 真实浏览器验收

- 使用本项目已有 Playwright Python + 隔离 uvicorn 应用/临时 DB/mock provider 编写 acceptance/browser_acceptance.py；成功启动浏览器并打开隔离首页、点击进入学习空间；但隔离应用未提供现有主前端的完整初始化/路由元素（主页静态骨架无 chatInput；点击进入后找不到“资料问答”链接，hash 导航后 #chatInput 仍超时；页面错误列表为空，疑似隔离 app 静态/启动引导不完整）。**未完成主助手/小涯桌面与移动端的真实 DOM 首字、引用清洗、取消、旧 JSON、切换/预热交互验收，未标记通过。** 现有证据仅：前端 110 单测通过；后端 SSE 集成测试通过（≥2 content+done、gate 首帧、JSON 兼容、无重复调用）；Playwright 基础设施与页面部分加载已记录 evidence/browser-acceptance.log。需在正式验收环境或补全隔离前端静态服务后重新执行任务七。

## 8. 可以安全开启的配置（仍待用户批准与维护窗口重启）

- 建议可开启：XUEYA_RETRIEVAL_SNAPSHOT_CACHE=1、XUEYA_RETRIEVAL_PARALLEL=1、XUEYA_EMBEDDING_QUERY_CACHE=1（TTL=600、MAX_ENTRIES=128）、XUEYA_EMBEDDING_CONNECTION_REUSE=1；主优化完整 flags-on 回归 1358 passed/7 skipped；新单测/集成/flags-off 全套/前端 110 通过；热态合成检索 P50 2427→509ms（-79%）、DB 调用 1235→4、冻结结果一致。内存默认 1 条/128MB 单快照；建议生产先只开 snapshot+parallel，再开 embedding cache/connection reuse；启用前只读确认内存余量并监控 RSS。
- 不建议开启：XUEYA_EVIDENCE_VERSION_FASTPATH=0（见第 6 节，安全机制未证明且实测更慢）；XUEYA_TEXT_RESERVED_SLOTS=0（仅独立定向 58 项与资源单测，未做完整模型/真实并发与饥饿/队首阻塞验证，按任务要求暂不生产启用）。
- 未验证真实外部 API 收益：合成 mock 的 +79% 不能当作真实端到端；真实 Embedding 4~9s/模型 22~31s 仍主导，启用需生产只读配对测量。

## 9. 暂时不应开启的配置

XUEYA_EVIDENCE_VERSION_FASTPATH、XUEYA_TEXT_RESERVED_SLOTS，以及任何增大快照 LRU 上限到多课程/大向量集合的配置（单快照 RSS 增量约 +323MB，2 课程并发约 +644MB；默认 1 条/128MB 是本次安全默认）。未授权也不得开启真实 API 配对探针。

## 10. 真实 API 测试方案与预计调用次数（未执行）

- 隔离测试环境（不碰生产 DB/配置），用户授权后：对当前模型/embedding 不更换参数，选 3 个非敏感问题（冒泡、最小生成树、简单追问），分别测冷态（新进程/无 cache）与热态（重复同问）、开关 off/on 配对；各 5 次重复（共约 30 次文本调用 + 30 次查询 Embedding，可按预算降到 5 个配对=10 文本+10 Embedding）。记录：客户端/服务端检索 span、Embedding connect/TTFB/total、模型 TTFT、流式总时长、首可见正文（浏览器）、完整答案；统计 P50/P95、冷/热、重复/新问题、错误/长尾；预计费用按供应商报价单列，不自动重试，设置硬调用上限与预算；实际执行须另一轮明确授权。真实测试重点复现生产本地 7~9s vs 隔离 2.4s 差额（加生产内只读 span：sources/current_library/lexical/vector/exact/read/compress/预热/事件循环 lag），不在生产启用前猜测。

## 11. 交付与约束

- 本轮新增/修复文件：backend/xueya/corpus_cache.py（内存统计、warm、默认容量）、backend/xueya/app.py（bootstrap/workspace 预热触发）、backend/xueya/rag_service.py（schedule_warm）、tests/python/test_performance_optimization.py（warm/memory 测试）、performance-optimization/bench/{memory_benchmark.py,concurrency_benchmark.py,evidence_audit.py}、acceptance/{flags_plugin.py,equivalence_matrix.py,browser_acceptance.py}、evidence/*；更新 FINAL_ACCEPTANCE_REPORT/PROGRESS 及交付报告说明（旧交付报告未重写）。
- 未改生产配置/数据库/模型/Prompt/严格审核；未 commit/push/deploy；保留用户既有未提交改动；生产 /api/health 仍 ok=true, engine=deepseek, model=deepseek-v4.1-flash（只读检查）。
- 待用户决策：是否授权维护窗口启用安全四项配置（需重启/重新登录）、是否安排正式环境浏览器验收、是否追加 schema 级 scope_revision（修复证据版本安全与性能）、是否批准真实 API 配对测试预算。
