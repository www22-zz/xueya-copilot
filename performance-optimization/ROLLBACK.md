# 回退与启用说明（performance-optimization/ROLLBACK.md）

## 1. 当前状态

- 生产服务未重启、未启用任何新开关；生产 4173 仍运行优化前进程（PID 44796），数据库/配置/模型未改。
- 所有优化默认关闭：Config 新字段默认 False/0，load_config 仅在对应环境变量为 1 时开启；测试/基准由隔离环境显式开启。
- 前端 app.js 的 SSE 客户端已写入工作区，但生产仍服务静态文件；旧后端没有 /companion/stream 时客户端自动回退原 JSON /companion/chat，因此向后兼容，不需要为前端单独回退。
- Schema 无变更、无 migration、无新持久化缓存；新缓存均为进程内可丢弃数据；不需要清理数据库。
- 工作区此前已有大量未提交改动（HEAD e38871dc…），本次未 reset/clean/checkout/stash/commit/push；回退时只处理本次文件，不得覆盖用户既有改动。

## 2. 首选：配置开关回退（不改代码）

移除以下环境变量或设为 0，并重启服务加载配置（由获授权者在维护窗口操作；本次未执行）：

- XUEYA_RETRIEVAL_SNAPSHOT_CACHE=0
- XUEYA_RETRIEVAL_PARALLEL=0
- XUEYA_EMBEDDING_QUERY_CACHE=0
- XUEYA_EMBEDDING_CONNECTION_REUSE=0
- XUEYA_EVIDENCE_VERSION_FASTPATH=0
- XUEYA_TEXT_RESERVED_SLOTS=0

只回退单个子系统也可独立关闭：快照/并行/evidence fastpath/embedding query cache/connection reuse/reserved slots。关闭后走原来的 _search_uncached、原逐 chunk evidence_current、原每次新建客户端、原共享 API 池和原逐字 JSON 小涯；行为恢复到既定实现。新前端 SSE 调用404时自动 JSON fallback；如需彻底关闭小涯 SSE，可只回退 frontend/js/app.js 的 askCompanion 段落（保持原 /companion/chat 调用），或保留后端流式入口不影响旧客户端。

## 3. 代码级回退单元（最小粒度）

按本次修改单元列出（行号会漂移，按文件/符号检索）：

1. 停用快照缓存：关闭 XUEYA_RETRIEVAL_SNAPSHOT_CACHE；必要时删除 backend/xueya/corpus_cache.py 的 CorpusSnapshotCache 并在 RagService 移除 configure_optimization/snapshot_stats/_search_cached，恢复 search 直接走 _search_uncached 主体；或保留新文件但开关为0（旧 search 保留为 _search_uncached）。
2. 停用并行：关闭 XUEYA_RETRIEVAL_PARALLEL；RagService._search_cached 中恢复串行 lexical→await embedding（可保留快照）；SEARCH_EXECUTOR 可移除。
3. 停用查询缓存/连接复用：关闭 XUEYA_EMBEDDING_QUERY_CACHE / XUEYA_EMBEDDING_CONNECTION_REUSE；可删除 backend/xueya/embedding_cache.py；rag_api.py 默认 reuse_http=False 等同每调用新建；rag_moark.py 去掉 query cache 分支。
4. 停用 evidence fastpath：关闭 XUEYA_EVIDENCE_VERSION_FASTPATH；agent.py 的 evidence_guard 分支不创建，恢复原每 chunk evidence_current（原检查仍在）；可删 EvidenceVersionGuard/evidence_scope_token。
5. 停用预留槽位：XUEYA_TEXT_RESERVED_SLOTS=0；Resources 默认 reserved=0 行为与原实现等价；provider.py 的 purpose='text' 在 reserved=0 时无差异，可改回原 acquire_wait 调用。
6. 关闭小涯 SSE：删除 companion_api.py 的 /companion/stream 路由和 companion_stream.py，回退 app.js askCompanion 的 SSE 尝试；旧 /companion/chat 仍可用，JSON 契约未改。

回退顺序建议：先关闭所有 XUEYA_* 优化开关验证是否恢复（不改文件）；若问题在特定子系统再按上述单元回退代码并运行对应回归（flags off 现有测试与 flags on 新增测试）。无数据库回滚需要；若发现缓存导致过期数据，关闭开关+重启即丢弃内存快照/缓存；如怀疑前端新缓存，清理页面 Service Worker/浏览器缓存（本次未改 SW 缓存版本，未清理用户数据）。

## 4. 生产启用建议（需用户批准）

本次未自动启用/重启。建议经用户明确同意后在维护窗口：

1. 只读确认当前 health、PID、账号状态，备份/确认无写入（不要修改生产 DB）。
2. 在正式 .env 添加（或由启动环境注入）：XUEYA_RETRIEVAL_SNAPSHOT_CACHE=1、XUEYA_RETRIEVAL_PARALLEL=1、XUEYA_EMBEDDING_CONNECTION_REUSE=1、XUEYA_EMBEDDING_QUERY_CACHE=1、XUEYA_EMBEDDING_QUERY_CACHE_TTL_SECONDS=600、XUEYA_EMBEDDING_QUERY_CACHE_MAX_ENTRIES=128、XUEYA_EVIDENCE_VERSION_FASTPATH=1。XUEYA_TEXT_RESERVED_SLOTS 建议先 0，观察并发后再选 1（需确认供应商限额与 api_slots=4 的关系）。
3. 先只开 retrieval_snapshot_cache + retrieval_parallel，做一次维护窗口重启，验证 health/登录/正常问答/资料变更；再开 embedding_query_cache/connection_reuse；再开 evidence fastpath 并观察 stale/错误日志。每步观察 CPU/内存（快照内存约 43.6MB 原始向量的 Python 表示，缓存上限 192MB/8 条）、SQL 延迟、错误率。
4. 生产启用会重启服务并清空登录会话（当前运行方式），需要用户重新登录；需用户确认窗口。真实外部 Embedding/模型 API 配对测试需用户单独授权预算；未授权前不做。
5. 若启用后需回退，使用第 2 节开关回退或按第 3 节分单元回退；不得用 git reset/clean 等破坏用户已有未提交改动。

## 5. 数据兼容性

无 schema/数据格式变化；所有表、实体、revision、向量格式/identity 不变；新缓存只读派生、不写库；关闭开关即不创建缓存；重启自动丢弃。现有数据与严格模式审核/预算/引用校验未改。
