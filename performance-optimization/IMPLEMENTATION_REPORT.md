# 实现报告（performance-optimization/IMPLEMENTATION_REPORT.md）

## 1. 范围与开关

依据《学涯 Copilot 性能优化技术框架与实施步骤》，保留 SQLite、现有模型/Embedding/检索算法与问答模式。所有新优化默认关闭，沿用 backend/xueya/config.py 的 Config/load_config 环境开关；生产未重启、未启用。开关：

| 环境变量 | Config 字段 | 默认 | 作用 |
| --- | --- | --- | --- |
| XUEYA_RETRIEVAL_SNAPSHOT_CACHE | retrieval_snapshot_cache | 0 | 版本化课程资料快照与归一化向量复用 |
| XUEYA_RETRIEVAL_PARALLEL | retrieval_parallel | 0 | lexical 与外部查询 embedding 并行（使用有界线程池） |
| XUEYA_EMBEDDING_QUERY_CACHE | embedding_query_cache | 0 | 查询向量有界缓存 |
| XUEYA_EMBEDDING_QUERY_CACHE_TTL_SECONDS | embedding_query_cache_ttl | 600 | 查询缓存 TTL |
| XUEYA_EMBEDDING_QUERY_CACHE_MAX_ENTRIES | embedding_query_cache_max_entries | 128 | 查询缓存容量 |
| XUEYA_EMBEDDING_CONNECTION_REUSE | embedding_connection_reuse | 0 | Embedding/OCR/rerank 共享 HTTP client |
| XUEYA_EVIDENCE_VERSION_FASTPATH | evidence_version_fastpath | 0 | 流式 chunk 版本令牌短路高成本复核（最终复核保留） |
| XUEYA_TEXT_RESERVED_SLOTS | text_reserved_slots | 0 | 为文本模型预留 API 槽位（0~api_slots） |

新增字段类型/范围在 Config.__post_init__ 校验；load_config 读取 env（默认 0/600/128）。未修改 .env 或生产配置。

## 2. 阶段 1：课程检索内存化与去重

新增 backend/xueya/corpus_cache.py：

- **CorpusSnapshotCache**：按 (user_id, course_id, embedding identity canonical JSON) 分键的进程内 LRU；max_entries=8、max_vector_bytes=192MB；线程锁保护条目；get_or_build 每次计算 token、命中需 token 一致，否则重建；构建前后 token 变化则丢弃重建，不发布混合快照；记录 hits/misses/rebuilds/evictions/cached_vector_bytes。
- **版本 token**：entities(kind in document/source/artifact/vector) 的 COUNT/SUM(version)/MAX(updated_at) + courses.version。所有 Repository.put 都会递增 version/updated_at（repository.py:62-74）；删除/替换/上传/OCR/索引/导入/迁移写 entities 或 courses；因此 token 变更自动失效。构建过程若遇并发写 token 改变则重试，再基于最新值构建；独立 scope（含 public local-user）分别缓存，不跨用户共享私有视图。
- **快照内容**：sources（经原 RagService.sources() 校验，保留原 list 顺序与字段含 version）、active documents、embedding identity 对应的 normalized eligible vectors 列表（逐条保留原 identity/textHash 校验和 normalize）；无效向量标记 vector_error，沿用原 VECTOR_API_UNAVAILABLE 降级。
- **初始化方式**：rag_http.install_rag 在首次 lifespan 创建 RagService 后按 Config 调用 rag.configure_optimization(snapshot_cache=..., parallel_retrieval=...)；configured_service 增加可选参数（默认 off，兼容直接调用者）。
- **RagService.search** 改为包装：开关关闭时调用原 _search_uncached（原实现原样保留）；开启时 _search_cached：
  - 对 document_ids/section 先按原校验规则过滤快照 sources；eligible 按同一 source id 过滤；保持原来源顺序。
  - vector 路径使用缓存的 normalized 向量，不再逐向量 repo.read/json.loads/normalize；不再逐候选 self.read（原逻辑用于防并发变化）。
  - 在 await embedding 之后、使用 ranked 之前调用 cache.is_current(scope, snap)；若期间有写入，最多重试一次缓存路径，否则回退原安全 _search_uncached。消除过期快照发布。
  - 保持 lexical → exact → fuse → preserve_definitions → preserve_sections → compress → conflicts 的算法与 tie-break；exact/fuse/preserve/compress 纯函数未改，未改 top-k/阈值/RRF/排序规则。因为仍使用原 Python exact，无 float32 近似并列问题，未改变浮点计算顺序。
- **请求内复用**：Skill/Agent 其他路径未改；当前仅 cached search 内复用快照 source/artifact 校验结果与 normalized vectors（与阶段目标一致；不改变严格/联网/Planner/fallback 路由）。

## 3. 阶段 2：Embedding 连接与查询缓存

新增 backend/xueya/embedding_cache.py：

- **EmbeddingQueryCache**：OrderedDict 容量/TTL；key = digest({version=embed-query-v1, identity, user, course, actual sent text})（scope.user_id + course 隔离；identity 含 provider/model/revision/dimension/adapter；实际发送文本含追问 rewrite 结果）；不存原文，不持久化；只用成功且 list 维度匹配、有限数值通过校验的结果（compute 已 normalize）；异常/取消/空结果不缓存；单键 single-flight：共享 asyncio.Task，调用者用 asyncio.shield，某个调用取消不取消其他等待者；失败后移除 flight，后续可重试（无自动重试本身）。
- 接入：QwenEmbeddingProvider.embed 和 base EmbeddingProvider.embed 在 query=True 且单文本时走 cache.get_or_compute；cache 为空/关闭时原 _embed_uncached 原样执行；document/index（query=False、多文本批）不缓存 query 层（仍由既有 SQLite 向量缓存复用）。cache 命中在任何 ApiClient.post/invoke acquire 之前，不占 API 槽。
- **连接复用**：ApiClient 增加 reuse_http / _new_http_client / _client()（async contextmanager）/ aclose()；按 event loop 隔离缓存 httpx.AsyncClient，配置 timeout、follow_redirects、transport 与 Authorization 头不变；原有 invoke 的 asyncio.timeout、账本 insert/update、finally release 完全保留；每次调用结束后不再 close 持久 client。install_rag 的 lifespan 在 finally 遍历 embedding/rerank/ocr 调 aclose（测试/正常关闭释放）。
- rag_http.configured_service 支持连接/查询缓存参数并为 Qwen/base embedding 安装 EmbeddingQueryCache（TTL、容量、dimension 取自 settings）；未启用时不创建，不改变原 per-call client。

## 4. 阶段 3：检索并行化

- RagService._search_cached 在执行 eligibility（快照或无 embed 等）后，若 retrieval_parallel 开启且 eligible 非空：
  - 用全局有界线程池 SEARCH_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="xueya-search") 执行纯 CPU 的 lexical(rewritten, sources)；
  - 同时 await 外部 embedding.embed；exact 在 await 后计算；若 lexical 抛错/取消，future 清理并传播；embedding 异常按原 VECTOR_API_UNAVAILABLE 降级，仍等待 lexical 并继续 fuse（保留原降级行为）；没有 eligible 时不调用 embedding（原语义）；任何路径不重复 lexical（修复初版发现）。
- 仅缓存路径启用 parallel 开关（独立 flag；snapshot off 时仍走原串行实现）；事件循环在等待外部 query 时可以用线程做 lexical；线程池有界，不使用无限默认 executor。

## 5. 阶段 4：证据校验优化

- corpus_cache.EvidenceVersionGuard：收集当前 scope 与所有非网页来源的 scopeOrigin / public platform origin；初始化与每次 current() 调 evidence_scope_token（每 origin 两条 SQL：entities 聚合 + courses version）；current() 异常返回 False（保守）。
- agent.py policy_stream 默认增强路径加入 evidence_guard（仅当 Config.evidence_version_fastpath 且 stored/course_sources）：对每个模型 content chunk，在 yield 前：
  - guard 存在且 current() → 短路高成本 evidence_current；
  - 否则调用原 evidence_current(scope, course_sources, snapshot)；若失败按原逻辑抛 STALE_EVIDENCE；若成功但 guard token 已变（非证据变化）则 refresh；guard 初始化失败回退原逻辑。
  - 最终发布前的原证据复核（原代码中 raw 检查/结束 STALE_EVIDENCE）保持不变；取消/断流/partial 原有释放与终态未改；strict 模式 review/校验未改。
- 可证明的安全边界：任何 entities(document/source/artifact/vector) 或 course 写入改变 token（同一 Repository 写路径）；在 token 未变期间，证据 source/doc/artifact 内容与 snapshot 不变，等价于原全量检查；任何变化都回退完整原校验，最终发布仍完整校验。不覆盖独立库表 permission 变更，但原 evidence_current 也不覆盖 account 权限表；scope 授权路由仍在入口执行。

## 6. 阶段 5：API 并发资源与超时

- resources.Resources 增加 reserved_text_slots（default 0）与 _active_nontext；set_reserved_text_slots 校验 0..api_slots；_has_capacity：总 active<limit；非 text purpose 额外受 api_slots-reserved 限制；_slot(resource, purpose) 记录并释放 nontext；release 幂等且唤醒等待者。acquire/acquire_wait 保留原参数兼容并新增 purpose（默认 other）；acquire_wait 原有 FIFO/超时/取消清理逻辑未变，只在容量判断加 purpose。
- provider.DeepSeekProvider 的 acquire_wait 传 purpose='text'；Embedding/OCR/rerank 的 ApiClient.invoke acquire 默认 other；因此预留槽位只在非文本已占满（保留槽数）时阻止非文本，而文本可用保留槽，不持有 A 等 B，不存在新增锁顺序。app.py/cli.py 按 config.text_reserved_slots 设置；现有 Platform 默认 0，未配置环境行为完全不变。
- 未修改 api_slots 默认值、未增大 timeout、未加自动重试。报告审计指出的 provider.stream timeout=60s 与历史 80.7s 不一致：本次先核查代码（asyncio.timeout + httpx timeout + read timeout 语义）未能在无真实付费复现下证明根因，因此未改，列为需用户授权的真实 API 验证项。

## 7. 阶段 6：小涯 SSE 与前端

新增 backend/xueya/companion_stream.py；companion_api.py 新增 POST /api/learning/space/companion/stream：

- 复用原 authorize、_clean_question/_clean_history/_course_id/_scope、Q.thinking_options、provider.stream、Q.sanitize_citations、mapCompanionReply 映射；旧 POST /api/learning/space/companion/chat 完全保留。
- 事件：workflow(stage/status/label) → content(增量 text/model) → done(ok=true, reply=同原 JSON 契约，含 status/route/engine/answer/answerStatus/sources/links/...); 失败前无正文 → done(unavailable reply，同一轮不重试)；已有 content 后失败 → error(error, partial=true)，不二次生成；系统指南先走 GuideKnowledge、来源投影与清洗，保留缓冲后一次验证 content + done（规范允许必要缓冲）；SSE 使用 ClosingStreamingResponse、no-store、X-Accel-Buffering:no。
- 前端 frontend/js/app.js askCompanion：优先 fetch /companion/stream + window.XueyaSSE.readSSE；content 到达立即累加并 onUpdate({answer:text})；done 用原 mapCompanionReply 归一化；404/非 SSE（旧后端）自动走原 JSON /companion/chat；请求失败且已有正文时返回 partial 状态保留文本、不重生成；无正文失败才走原 askInline fallback。旧 JSON 路径仍存在；未伪流式（不先收完整答案再播放）。
- 平滑 reveal 未改，SSE 内容仍会被前端现有渲染/节流管理；未改动 history/reduced-motion 逻辑。真实浏览器首可见 DOM 与移动端需 Playwright 验证（本次未提供浏览器工具测试，仅前端 110 单测与后端 SSE 集成测试 + 代码审查）。

## 8. 修改文件与回退单元

新增：backend/xueya/corpus_cache.py、backend/xueya/embedding_cache.py、backend/xueya/companion_stream.py、tests/python/test_performance_optimization.py、performance-optimization/（报告、bench、evidence）。
修改：backend/xueya/config.py、rag_service.py、rag_api.py、rag_moark.py、rag_http.py、agent.py、resources.py、provider.py、app.py、cli.py、companion_api.py、frontend/js/app.js、tests/python/test_qa_refactor_acceptance.py（仅追加 2 个性能集成测试）、scripts 无。
未修改：数据库 schema/migrations、模型/embedding 身份/检索排序参数、Prompt 规则、严格审核、生产 .env、生产数据、sw.js、现有用户改动。

## 9. 未完成/需进一步验证

- 生产真实 Embedding 4~9s、真实模型 22~31s 的端到端改进需要生产启用/重启或隔离真实 API 配对测试；未经授权未执行，不能把 mock 结果当真实收益。
- 生产本地 7~9s 中相对只读基准的 4~6s 差额仍部分原因未知；本次快照复用了审计确认的向量装载/归一化/候选重读与重复查询，合成基准 hot 2427→509ms；生产实际节省需启用后只读对比。
- 并发 N=1/2/4 全链路压力/事件循环 lag 未做完整隔离基准（只做资源单测、现有测试）；预留槽位默认 0、未生产验证。
- 每 chunk evidence_current 的精确计数/耗时未单独打点；已用集成 stale 测试验证安全等价与回退路径，生产耗时收益未测。
- 60s 超时与 80.7s 历史流不一致未定位；未改 timeout。
- 使用 NumPy 未安装；未安装依赖，向量矩阵使用缓存 Python normalized list（仍调用原 exact）；未引入新架构/向量库。
