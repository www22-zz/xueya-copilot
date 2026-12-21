# 学涯 Copilot AI 问答重构交付报告

日期：2026-12-19  
工作目录：C:\Users\12638\Desktop\web  
基线 HEAD：e38871d（codex/fix-learning-load-acceptance）  
需求依据：C:\Users\12638\Downloads\学涯Copilot_AI问答重构_Agent执行提示词.md、学涯Copilot_AI问答重构_技术方案.md（已完整阅读并据此实现）

## 1. 执行摘要

本轮在不改变页面布局、学习中心、题库、考试、学情、计划等无关功能的前提下，重构了主问答、小涯桌宠、联网、来源与流式契约：

- 主问答默认改为资料增强（sourcePolicy=augmented）：一次文本生成、真实渐进 Markdown SSE、无需 claims/整段审核/Planner/通用回退；没有相关资料时直接一次通用回答。
- 严格资料（sourcePolicy=strict 或明确“仅依据教材/不要外部知识/引用原文”等）保留结构化 claims + 整段正文审核 + 至多一次摘录修复；证据不足/审核失败 fail-closed，不自动切无引用通用答案。
- 修复主 RAG 全授权作用域召回：不再受 48 条预截断上下文限制；从 ScopeAdapter 全授权检索 + 授权关键词召回补充未索引/旧来源，保留权限、documentIds、版本和脱敏校验。
- 联网开关真实生效：webSearch=true 且非 strict、非私密查询时，即使带默认 documentIds 也执行公开查询，并与课程资料同轮进入同一生成上下文；strict 跳过并可见提示；失败/无结果/未配置/跳过分别报告；公开查询不携带历史/原文/私有标记。
- 深度思考改为独立能力策略：默认 unknown 不伪造启用，仅显式能力确认 enabled 时发送 enabled；默认/未验证/被配置关闭时发 disabled 并给出可见 notice；与 web/资料策略/fastMode 解耦。
- 小涯分类、短语门禁、页面/历史追问、来源字段、not_found/unavailable 状态与共享基础提示词修复；普通学习/编程问题不再因“设置/课程/数据/怎么”被误判拒答；未知系统功能继续不编造。
- 图片能力门控与实际 provider 一致：不再把主/音频网关隐式当作图片能力；未配置时明确 IMAGE_MODEL_NOT_CONFIGURED，独立视觉 provider 才启用。
- 考试 AI 锁覆盖新增路径：小涯 /api/learning/space/companion/chat、图片 /api/learning/chat/respond、/api/learning/agent-runs* 与旧路径统一受有效考试 409 EXAM_AI_FORBIDDEN 限制。
- 前端实现真实 SSE 增量、partial/stale/unavailable 状态与 notices、稳定引用/来源点击、严格“仅资料”开关、page/scopeKind、followupIndex 修复、删除资料清理旧 scope、模型 URL 来源白名单。
- 新增 51 个离线验收测试（T01–T35 矩阵）和前端 13 个新测试；迁移旧测试以匹配新策略，保留权限/证据/预算/写操作禁止等安全断言。

结论：核心实现、离线验收与用户后段授权后的最小真实 API 探测完成。真实探测（仅 opencode go deepseek-v4.1-flash，2026-12-19）验证：augmented 1 次调用可渐进返回合法 Markdown 引用；strict 2 次调用（生成+审核）可返回 reviewed-narrative 且只保留真实引用；deepThink enabled 参数被接受并返回 reasoning + 正文。仍无真实联网/Tavily/Embedding/OCR/索引重建/浏览器 E2E，也未做新旧同条件大样本质量或时延评测；不能把离线与小样本探测当作全面线上效果证明。详见第 7、8 节与合规说明。

## 2. 基线、状态与约束

### 2.1 初始基线

- 分支/HEAD：codex/fix-learning-load-acceptance @ e38871d。
- 开始前工作区已有用户未提交修改（保留未回退）：app.py、catalog.py、catalog_api.py、learning_loop.py、portable_corpus.py、portable_knowledge.py、rag_scope_adapter.py、server.py、frontend/index.html、frontend/js/course-center.js、practice-view.js、services/platform-client.js、services/practice-client.js、sw.js、tests/python/test_book_page.py、test_portable_knowledge.py、test_stage01_catalog_api.py、tests/unit/learning-page-cache.test.js、streaming.test.js，以及未跟踪的 学涯Copilot_AI问答系统完整技术架构.md。
- 本轮开始前未改写上述既有改动；其中 app.py、streaming.test.js 等在本轮因新需求叠加了修改，均保留原有含义。
- 基线抽测：test_fast_qa / test_fast_mode / test_rag_general_fallback / test_chat_experience / test_web_search_toggle 曾 58 passed 1 skipped（修改前，仅作为本机基线记录）；未把历史 1271 passed 日志当作本轮结果。
- 未执行 git reset --hard、git checkout 清理、提交、推送；未删除数据库/学习记录；未重建任何向量索引；未覆盖 .env。

### 2.2 环境说明（重要）

- 本会话 SQLite 在系统默认 TMP 不可写时会在较大写入需要临时文件时报 sqlite3.OperationalError: unable to open database file（如 test_queue_calculation revision=4 发布）。将 TMP/TEMP/TMPDIR 指向工作区内可写目录后，该类测试通过。这是验证环境问题，不是问答逻辑；最终测试命令在第 7 节给出。
- 运行 pytest 请设置 COMPANION_SKIP_REAL_EMBED=1 或不要设置 COMPANION_RUN_REAL_EMBED=1；小涯真实 embedding opt-in 测试已改为默认 skip（见合规说明）。

## 3. 修改文件（模块归属）

### 3.1 新增文件

- backend/xueya/qa_policy.py：共享基础/角色/严格/增强/指南提示词、sourcePolicy 解析、严格指令识别、page/scopeKind 规范化、长度/引用清理、公开查询清洗、thinking 能力策略、main 系统问题分类器、个人数据/Planner 触发规则、指南来源对象与链接、增强消息构造。
- tests/python/test_qa_refactor_acceptance.py：T01–T35 离线验收矩阵（51 个用例）。
- tests/unit/qa-frontend.test.js：13 个前端增量契约测试。
- 交付文档：docs/api-contracts.md 追加“2026-12-19 重构后的当前协议”章节；本报告。

### 3.2 问答后端

- backend/xueya/agent.py：normalize_request 新字段；workflow 内新建权限/范围/前序来源内部数据并接入 policy_stream；新增 _guide_knowledge、_retrieve_full、_previous_evidence、_search_web_public、_fixed_learning_stream、policy_stream、_strict_stream；evidence_current 支持压缩片段校验；policy_stream 全分支状态/来源/notice/run 状态；默认 ask 不再走 with_general_fallback。
- backend/xueya/config.py：新增 AI_THINKING_CAPABILITY（enabled/disabled/unknown，默认 unknown）；图片配置不再隐式继承主/音频 base/key；keep load_config 验证。
- backend/xueya/qa_latency.py：新增 embeddingCalls、webCalls、classificationCalls、planner、failure 字段（旧字段保留）。
- backend/xueya/rag_service.py：仅加查询 embedding 计数（不改变检索逻辑）。
- backend/xueya/answer_cache.py：版本 answer-cache-v2；新增 variant key 支持 sourcePolicy/deepThink/thinking/scopeKind；KEEP 增加 proseReview/semanticReview/sourcePolicy。
- backend/xueya/chat_attachments.py：image_provider_for 统一门控与实际 provider；明确独立/主视觉能力；图片 done 补 sourcePolicy/scopeKind/semanticReview/answerStatus 默认字段。
- backend/xueya/learning_ui_api.py：media() 与 capabilities.image 与实际图片 provider 一致（不再凭遗留 image_model 名误报）。
- backend/xueya/app.py：AI 考试锁路径扩展（含小涯、图片、agent-runs）。

### 3.3 小涯

- backend/xueya/companion_knowledge.py：KNOWN_ROUTES 统一到共享白名单；is_system_question(question, history, page) 包装与上下文；guide_query/gate_query；search gate_text；短语覆盖门禁重写（真实实质短语覆盖 + 允许格式修饰/拒绝未知功能）；检索与页面提示。
- backend/xueya/companion_api.py：共享基础/角色提示词 + 指南规则；system/not_found/general/unavailable 协议；sources id/title/location/path/route/quote/excerpt/isGuide/steps；links 白名单；general 错误真实 unavailable；general 一次流式收集；可选 page/deepThink；固定无异常文本泄露 warnings。

### 3.4 前端

- frontend/js/services/chat-service.js：SSE 渐进（JSON 分片 + format=markdown 原始增量）、streamed/progressive、partial/stale/unavailable/cancelled、断流保留部分正文、来源/notice/webStatus/retrieval/links 透传、小涯 mapCompanionReply、新引擎文案、假链接不渲染。
- frontend/js/app.js：page/sourcePolicy/scopeKind/webSearch/deepThink 透传；followupIndex 先 historyFor 后清空；partial 不进推荐/不重播；notices/links 写入消息；chat 渲染 allowedUrls；小涯 page 与映射；askInline page策略。
- frontend/js/workspace-controller.js：strictSources/deepThink/webSearch 默认与持久化、toggleStrictSources、删除资料清理 selectedDocuments/会话 scopeDocumentIds/localStorage scope、openSource 兼容 excerpt/quote/http(s)、removeDocumentFromScopes 导出。
- frontend/js/ui/workspace-views.js：“仅资料”开关、partial/notices 状态行、course/web/guide 来源 chip、links 按钮、推荐条件、allowedUrls 传递。
- frontend/js/ui/rich-content.js：link 白名单（仅 allowedUrls 内 http(s) 可点击，其余纯文本；未传 options 保持旧兼容）。
- frontend/js/study-companion.js：not_found 信息态 vs unavailable 失败态；来源 quote 兼容；links 白名单；页面/历史上下文展示。
- frontend/js/state/workspace-store.js：webSearch/deepThink/strictSources 持久化归一。
- shared/contracts/index.js：规范化保留 sourcePolicy/scopeKind/page/webSearch/deepThink（非法值丢弃）。
- frontend/js/knowledge-base.js、frontend/js/courses-workspace.js：删除资料同步清理 scope；随堂问答渲染 allowedUrls。

### 3.5 测试迁移（保持安全断言，不靠删测试过关）

- 新增/重写：tests/python/test_qa_refactor_acceptance.py、tests/unit/qa-frontend.test.js。
- 迁移：test_fast_qa.py、test_fast_mode.py、test_draft_stream.py、test_early_review.py、test_narrative_answers.py、test_answer_cache.py、test_rag_general_fallback.py、test_chat_latency.py、test_chat_answer_boundary.py、test_chat_experience.py、test_companion_api.py、test_companion_knowledge.py（真实 embedding 测试默认 skip）、test_api_agent.py、test_mcp_trace.py、test_agent_p1.py、test_stage11_learning_loop.py 等（最终以第 7 节实测结果为准）。
- 迁移原则：旧默认 claims/审核/回退断言按新策略改写；确需旧结构化能力的测试显式 sourcePolicy=strict；旧快速模式/草稿/回退链对 augmented 不再适用，更新为兼容/停用契约；伪造引用、未支持 claims、权限范围、预算、取消、缓存隔离、考试、写工具禁止等安全断言保留并加强。

## 4. 新旧流程与机制对照

| 项目 | 重构前（旧默认 ask） | 重构后（默认 augmented / strict） |
| --- | --- | --- |
| 普通问题路由 | 复杂词/长度/learning_goal 广泛进入 Planner 或 MCP 固定流程 | 一次生成；仅明确多数据域+组合连接词+计划/分析动作才 Planner；证明/推导/写代码/总结/逐步不触发 |
| 课程上下文 | normalize_context 截 48 条×1500 字符，MCP search_materials 只在该上下文搜 | ScopeAdapter.search 全授权范围（私有+可访问公共、documentIds/选中范围）检索 top retrieval_limit，再以授权全库关键词补充；上下文上限与预截断分离 |
| 普通资料回答生成 | claims JSON + 可选 draft/early review/finalize/repair + 失败通用回退 + 缓存 | 共享基础提示词+主角色+来源规则，一次文本生成，真 incremental Markdown SSE，程序核对引用 ID/范围/版本，无 claims/整段审核/回退/缓存 |
| 严格资料回答 | 默认 claims/审核可能被 prose_review=0、fastMode 或通回退绕过 | sourcePolicy=strict 或自然语言严格意图；结构 claims + 整段正文语义审核 + 至多一次摘录修复；不足/失败 unavailable/not-generated，无通用回退 |
| 联网 | 已有 documentIds 时 course_first 覆盖开关不联网；联网时又不带课程；检索薄、失败与回退混杂 | 显式 webSearch 且非 strict/非私域才调用一次；课程+网页同轮入同一上下文；跳过/空/失败/未配置四态可见；查询只从公开问题清洗 |
| 重思考 | 依赖省略字段或模型名，默认/配置分歧；fastMode 否决 | 能力显式配置；unknown/disabled 给 notice 并禁用；enabled 才发 enabled；与 web/源/fastMode 独立 |
| 小涯 | 宽泛关键词+单短语门禁；general 来源/状态不完整；路径未支持 page/历史上下文 | 保守分类+page/历史追问；实质短语门禁；真实来源 id/quote/excerpt；not_found 信息态、unavailable 失败态；共享基础提示词 |
| 图片 | 以遗留 image_model 名放行却向主文本 provider 发图 | 主模型本身视觉或显式独立视觉 provider；否则明确不可用；能力与真实请求一致 |
| 缓存 | v1 缓存默认 ask，策略变化可能串；augmented 缓存可能缓存未审核正文 | v2+变体键；augmented 不缓存；strict 仅审核后且当前证据一致时读写；取消/断流/过期/Web/不完整不写 |
| 考试/权限 | 旧路径有考试锁；新路径未覆盖 | 鉴权/账号/课程/来源范围不变；考试锁覆盖新/旧/小涯/图片/agent-runs；客户端只能传语境/策略选择，不扩权限 |
| 引用与链接 | 模型字符串、原始 URL 可点，来源 pin 与正文弱绑定 | 程序验证 cited ID 并过滤越界；sources 仅实际引用；sourceObjects 保留 course/web 类型；前端链接仅当前来源白名单可点；未知标记清除 |
| 状态/流式 | draft 预览、类型机重播、断流可能回退本地 | 默认真 SSE；partial 保留部分正文并标未完成；stale 撤回来源；unavailable 不留未核验正文；取消不写成功记录；done 覆盖流式文本不重播 |

## 5. 关键实现细节（含源码位置）

### 5.1 共享提示词与策略（backend/xueya/qa_policy.py）

- BASE_SYSTEM_PROMPT（约 L14）、MAIN_ROLE_PROMPT（L22）、COMPANION_ROLE_PROMPT（L24）为共享基础；STRICT_SOURCE_INSTRUCTION（L26）、AUGMENTED_SOURCE_RULES（L29）、GUIDE_SOURCE_RULES（L37）为策略追加。
- strict 路径在 build_messages 的旧结构提示前追加 BASE+MAIN_ROLE+STRICT，并追加 NARRATIVE_INSTRUCTION；augmented 使用 augmented_messages(question, history, sources, web_status, notices, guide, extra)，system 与 user JSON 数据边界分离，历史只在 user JSON 内，不进入 system。
- 系统指南与主助手均复用 shared guide_source_objects/guide_links/not_found_text/guide_answer_text；companion_api 用 Q.BASE_SYSTEM_PROMPT+Q.COMPANION_ROLE_PROMPT+GUIDE_SOURCE_RULES/GENERAL_RULES。
- sourcePolicy 解析 resolve_source_policy（L88）：strict 显式请求或严格语言；普通“结合/根据教材”保持 augmented；不信任 page/scopeKind/客户端来源扩权。
- 公开查询函数 public_web_query（L145）：删除代码块/URL、检测私有词（我的笔记/错题/密码等）、与来源原文/历史做 8 字/12 字归一化重合拒绝；限长 500；返回固定原因；日志不记录查询原文。
- 引用清理 sanitize_citations（L183）：只在代码区之外处理，支持中文紧邻 [1]（ASCII 字母数字下划线边界），移除越界标记；不改代码块内容。
- thinking_options（L212）：只有 capability=enabled 且未 disabled 且 deepThink=true 才 enabled；默认 unknown 发 disabled 并 DEEP_THINK_UNAVAILABLE；不依赖模型名/省略字段。
- main_is_system_question（L407）：产品/平台词、UI 功能词、计划/学习词分开；科技/学习主题、普通事实问句不误入指南；page 只作短指代语境；requires_planner（L516）不使用“详细/代码/证明/逐步”等关键词，而要求至少两个数据域+连接词+计划/分析/复习动作。

### 5.2 全授权检索与证据新鲜度（agent.py _retrieve_full L525；evidence_current L274）

- 先用 ScopeAdapter(platform, scope.user_id).search(rag, course_id, question, history, document_ids, budget=9000, limit=retrieval_limit)——授权检索（私有+可访问公共库）；document_ids 仅作范围内过滤。
- 对未索引/旧格式/新上传以及 RAG 检索不到的授权片段，再用同一 scope_library 的 lexical 补充并去重；authorized 列表来自 workflow 过滤后的完整 current_library（不再使用 48 条 normalize_context 结果作为召回上限）。
- 前序来源只在当前生效范围/文档过滤/选中 ID 允许且仍新鲜时合并；历史追问使用 rewrite_query；不跨课程、不读他用户资料。
- 检索失败/向量索引缺失/身份不匹配/embedding 异常：保留关键词降级结果；warnings/conflicts 进入 retrieval 与 notices；不触发付费重试。RAG 检索返回压缩片段时，evidence_current 用 ScopeAdapter.validate_citation 校验片段 quote/start/end/documentRevision/fileHash/textHash/version，而非旧 startswith 误判；删除/归档/替代/修订变更使片段失效。
- 保留限制：Planner/旧模式的 search_materials 仍在其旧 MCP 工具上下文范围内（当前 48 条预览），本轮按技术方案将其列为保留的过渡限制；主固定 RAG/严格问答、全授权作用域验收 T09 已修复。未新增任何工具权限或写工具。

### 5.3 augmented 主链路（policy_stream L927）

- 路由：身份/问候 → 系统指南（保守分类）→ 单文档规则计算（仍优先本地确定性；无 key 直接返回）→ 显式多步 Planner → 固定学习数据/学习工具 → 检索/联网 → strict 或 augmented。
- 默认普通问答不建立 MCP 课程搜索会话、不调 Planner、不产生 claims/draft/审核/缓存/通用回退；模型流式输出时每个 chunk 封为 {"answer":"..."} JSON 分片并带 format=markdown，结束后 done 覆盖最终 answer；流中每次校验课程证据新鲜度；语义不冒称已审核（semanticReview=not_run）。
- 只返回正文实际引用的合法来源：cited_sources 由 sanitize_citations 的编号得到；sourceObjects 仅这些来源；网页/课程同轮来源顺序稳定（course [1..] 然后 web），T17 断言两类可区分。若模型完全未标注引用则 sources=[]、verification=sources-not-cited（不展示未引用资料，不声称引用已核对）。
- 异常：无正文→unavailable + 候选参考来源 + notices/固定 reason；已流出正文→partial，保留截断正文与有效来源，notices=ANSWER_PARTIAL、无重试/无缓存/不请求建议；资料变化→stale、sources=[]、reason=STALE_EVIDENCE，已流出部分清理引用；用户取消/断流→不 yield done，run 记录 interrupted/cancelled。
- workflow 状态：partial→partial；unavailable/stale/cancelled→failed；正常→succeeded；不把 partial/失败写为成功。

### 5.4 strict 主链路（_strict_stream L1322）

- 无依据直接 unavailable/INSUFFICIENT_EVIDENCE，不调模型、不联网、不通用回退；有依据沿用 build_messages + 前置共享严格指令，输出 JSON schema。
- 即使配置 prose_review=0/fastMode 也传 prose_review=True、narrative=True；early review/failfast 每个 chunk 检查，gather 后再判定；失败走至多一次 repair_to_excerpts；仍失败/非法/伪造引文 unavailable/not-generated 或 stale，不发布未核验正文。
- 修复早期发现的两个缺陷：strict failfast 检查移出 feed 循环并覆盖 gather 后全 False；strict stale 依据异常 code=STALE_EVIDENCE 判定，输出 stale/[]（不再误为 unavailable 保留来源）。
- 缓存：strict 可缓存；variant 包含 sourcePolicy、deepThink、实际 thinking 模式、scopeKind；key 含 scope/question/snapshot/model/history/版本 answer-cache-v2；命中前重新验证证据当前；取消/断流/不可用/Web 请求不缓存；增强路径不碰缓存。

### 5.5 联网与深度思考

- webSearch=false：不调用 search_tavily/search_web，0 次；augmented 正常课程/通用回答。
- webSearch=true：strict 跳过并 WEB_SEARCH_SKIPPED + webStatus skipped/STRICT_SOURCE_POLICY；用户问题明确“不要联网”跳过；私密/长原文重合/空 query 跳过并给 reason；其余执行一次公开查询（平台存在时经 MCP search_web 网关，局部无平台时才直接 search_tavily 兼容本地）。课程与网页来源一起进入同一 prompt 与来源对象。
- webStatus 区分 disabled/skipped/ok/no_results/failed；原因区分 WEB_SEARCH_NOT_CONFIGURED/WEB_SEARCH_FAILED/WEB_SEARCH_TIMEOUT；notices 区分网页无结果、未配置、失败、跳过、私密跳过；失败不自动重试、不用模型知识冒充实时查证；日志不记录 query 原文或密钥。
- deepThink：见 5.1；augmented 与 strict 都使用；reasoning 事件仅透传展示，不进答案/证据/缓存；Planner/reviewer 保持 disabled。

### 5.6 小涯重构

- 分类：is_system_question(question, history=None, page=None) 在 companion_knowledge L73；shared main_is_system_question + 短追问上下文 + page 语境；测试 T21 覆盖正负样本及 page-only 追问“那在哪里打开”。
- 指南检索：query 独立问题不混 page；追问/page 指代用 planner_context_query；gate_text 对追问合并上一问、对页面提示不混 route 词；短语门禁 _substantive_phrases_allowed 要求至少一个真实覆盖的实质短语，允许 PDF/Word 等格式修饰；未知功能/动作词拼装拒绝。保留真实路由白名单。
- 来源：Q.guide_source_objects + path 补齐；同含 id/title/location/path/route/quote/excerpt/isGuide/kind/steps/section/docTitle；links 仅 KNOWN_ROUTES。
- 状态协议：system 成功 engine=guide-rag/local-guide、answerStatus=answered；未找到 status=not_found、route=system、engine=guide-not-found、answerStatus=not_found、answer=Q.not_found_text()、sources=[]、links 已知区域；general 成功 status=ok、route=general、engine=general-chat、answerStatus=answered、0 资料；general 失败 status=unavailable、answerStatus=unavailable、reason 固定码、warnings=[GENERAL_CHAT_UNAVAILABLE]、固定文案、无网络/异常详情。
- general 用共享 BASE+COMPANION_ROLE+无资料规则，历史/问题在 JSON 数据边界，一次流式收集；不联网/不读课程资料/不进 Planner；可选 deepThink 仍走能力策略。
- companion 模型失败时确定性 local-guide 回答并保留真实来源，标记 SYSTEM_GUIDE_MODEL_UNAVAILABLE；未找到不调用模型。

### 5.7 图像、配置与考试

- chat_attachments.image_provider_for：主 provider 实际模型为 MODELS image 时复用；否则必须显式 image_base_url+image_api_key+视觉 image_model 才构建独立 DeepSeekProvider，并复用平台/transport/账本。load_config 不再继承 main/audio base/key 给图片；.env.example 说明独立配置。
- 未配置图片时先于媒体处理返回 IMAGE_MODEL_NOT_CONFIGURED，不调用模型；media 能力字段与 media() 使用同一 provider 判定；有资料走新 policy_stream augmented，有/images guard；无资料走旧 general 图片路径（仍保持安全提示与账本），done 补全 sourcePolicy/scopeKind/semanticReview/answerStatus 默认字段。
- 考试锁 app.py 将 /api/ai*、/api/agent*、/api/topics、/api/questions、/api/suggestions、/api/learning/chat/respond、/api/learning/space/companion/chat、/api/learning/agent-runs* 纳入同一 active_exams/catalog_active_exam 判定；命中 409 EXAM_AI_FORBIDDEN，过期恢复；T32 覆盖 401 与 409。

### 5.8 固定数据工具与 Planner

- 新增 _fixed_learning_stream（agent.py L764）：错题/学情/到期复习/知识图谱等固定只读工具，经 MCP 白名单，不调用模型、不写库；空结果如实说“当前没有记录到错题”等（T25）；工具不可用明确 unavailable 不用推测；工具产出裁剪后进入 toolCalls（不把敏感原文整段回传）。
- Planner 仅 requires_planner=true 且平台/模型/规划配置允许时进入，且只读、有预算/步数/无进展限制；普通“证明/推导/写C++/详细/逐步/总结”不触发（T02/T03）；显式多步且只读、不写入（T26）；固定学习计划/复习仍优先本地工具与规则预览。
- 未更改考试、账号、受保护来源脱敏、版本/删除校验、工具白名单/预算、目录/学习循环等既有边界。

### 5.9 前端协议

- chat-service.prepare 增加 sourcePolicy/page/scopeKind/webSearch/deepThink 传递；success 支持新状态（partial/stale/unavailable/cancelled）；流式 content JSON 分片解析、streamed/progressive；done 直接覆盖最终正文，不重置打字机重复播放；断流已有 content/reasoning 保留 partial，不回落成通用不可用覆盖正文；用户 abort 保持取消语义。
- app.js askNow/askInline/askCompanion 发送 page、sourcePolicy（strictSources 时 strict，否则 augmented）、scopeKind；scopeKind 按 selectedDocuments/localStorage scope → explicit、否则远端资料 → default、否则 none；删除资料同步清理 selectedDocuments、各会话 scopeDocumentIds、localStorage 对应 id；followupIndex 在 historyFor 构造请求后才清空；partial 不进推荐；notices/links/answerStatus/retrieval/webStatus 写入消息并渲染。
- UI 新增“仅资料”开关（默认关，随工作区持久化；webSearch/deepThink 同样持久化，未定义归一为 false）；提示只依据课程/指南，不联网不补充外部知识；旧 web/deepThink 开关保留。
- 来源渲染支持 course/web/guide；图片/web 来源按 URL 新窗口打开；guide 来源打开含 quote 的来源对话框；links 仅真实 hash 可点。XueyaRich.render/inline 支持 allowedUrls，聊天主区/随堂渲染传入当前来源 URL 白名单，非白名单 URL 保留纯文本，越界/伪造引用不可点击、不误标审核通过。
- 小涯渲染映射 status/answerStatus/engine；not_found 作为信息结果展示“系统指南未收录”，不显示成模型故障；unavailable 走失败态；来源 quote/excerpt 兼容、链接白名单；页内/历史上下文由请求 page 传入。

## 6. 保留、停用与兼容边界

保留：
- /api/ai、/api/ai/stream、mode=summarize/quiz 的旧结构化/非流式路径与旧 _learning_stream、_web_search_stream、with_general_fallback、general_chat、draft 等实现用于兼容；普通 ask 不再走这些默认路径。
- ScopeAdapter/公共库投影/blackbox 保护、RAG 上传/解析/索引作业、OCR 限制与预算、MCP 只读工具/计划器/固定数据/缓存隔离/考试锁/鉴权与账号边界。
- 学习中心、资料库、题库、考试、学情、计划、媒体、目录等 UI/接口行为不变（除本报告列出的问答相关增加与修复）。

停用/不再作为主 ask 默认：
- 默认 claims JSON/整段审核强制链、draft 预览、48 条上下文召回、失败后自动无引用通用回退、normalize_context 预截断作为召回边界、fastMode 降级审核、按模型名/省略字段推断深度思考、遗留 image_model 名称直接作为图片门控、普通固定 RAG 的 MCP search_materials 往返。
- 旧 answer-cache-v1 条目不再读取；未删除数据库旧行，仅不命中。

## 7. 测试、验收与证据

### 7.1 已完成的离线验收

- 新增验收矩阵：tests/python/test_qa_refactor_acceptance.py → 51 passed（T01–T35，覆盖对应关系见测试函数名与本报告第 10 节）。全部使用受控 MockTransport/假搜索/合成向量，无真实外部调用。
- 前端：node scripts/test.js --frontend → 94 pass / 0 fail（含 qa-frontend.test.js 13 个新增测试与迁移后的 streaming 测试）。
- 小涯：tests_python/test_companion_api.py + test_companion_knowledge.py → 10 passed, 1 skipped（真实 embedding opt-in 默认跳过；后续重跑见下）。
- 验收覆盖要点：T01/02/03 本地/一次生成/复杂措辞不 Planner；T04/05/06 增强来源/代码例子/无资料一次通用；T07/08 严格结构化审核、证据不足与审核失败 fail-closed 无回退；T09 >48 全授权向量命中；T10 跨课程不泄露；T11 版本/删除 stale；T12/13 向量索引/身份/API 降级及零重试；T14–T19 联网课程同轮、关闭 0 次、strict 跳过提示、失败/空/未配置区分、私密/原文/历史不外发；T20–T24 小涯真实来源/分类/未知不编造/页面历史/降级与失败状态；T25 真实只读工具空结果；T26 显式 Planner 只读；T27 范围/历史 8×5000/page 白名单；T28 渐进 Markdown/无 draft/不重复；T29 假引用/假 URL 不可点；T30 断流/取消/超时/预算；T31 缓存与 deepThink/范围/来源策略隔离；T32 token/考试锁新旧及小涯/图片路径；T33 旧接口/legacy mode/图片未配置真实提示；T34 资料/网页注入仅数据；T35 推荐失败不阻塞。
- 未覆盖：真实浏览器 Playwright 实跑；真实 Tavily/联网搜索、真实 Embedding/OCR/索引重建。真实文本模型最小探测见 7.5；真实用户体感、生产数据上的引用语义正确率、旧/新同条件时延和质量对照仍无足够数据。

### 7.2 迁移后的旧测试与全量回归

- 已复跑通过（本机 Python 3.13.9 + 可写 TMP）：
  - 新增验收矩阵：tests/python/test_qa_refactor_acceptance.py → 51 passed（约 71s）。
  - 前端：node scripts/test.js --frontend → 94 passed / 0 failed。
  - 小涯：tests_python/test_companion_api.py + test_companion_knowledge.py → 10 passed, 1 skipped（真实 embedding opt-in 默认跳过）。
  - 旧结构化/claims/审核/缓存迁移：test_fast_qa/test_fast_mode/test_draft_stream/test_early_review/test_narrative_answers/test_answer_cache/test_answer_repair/test_review_latest_tiebreak/test_validated_vector_cache → 52 passed。
  - 旧 fallback/延迟/边界/图片迁移：test_rag_general_fallback/test_chat_latency/test_chat_answer_boundary/test_chat_experience → 55 passed, 2 skipped。
  - 旧解释/通用/栈队列/验收迁移：test_general_chat_format/test_explanatory_qa/test_stack_queue_grounding/test_stack_queue_material/test_ae_acceptance → 93 passed。
  - API/MCP trace 迁移：test_api_agent/test_mcp_trace/test_agent_p1 → 59 passed；test_stage11_learning_loop → 11 passed。
  - queue：test_queue_calculation → 28 passed（含 host-only 规则不进入默认生成/Planner 的新契约；TMP 可写前提）。
  - 旧 Agent/Planner/decision/finish/p0–p5：由迁移成员逐文件跑过通过；最终合并全量结果见下。
  - 图片能力门控改为显式独立 provider 后的媒体/视频旧夹具迁移：test_learning_pages.py、test_media_workspace.py 的 pages/media_client 夹具显式声明 image_model/image_base_url/image_api_key，保留真实视频帧/识别/语音/账本验证；test_learning_pages 3 passed、test_media_workspace 失败用例复跑通过。
- 全量回归（最终命令）：
  - 命令：在 PowerShell 设置可写 TMP/TEMP/TMPDIR=.pytest-tmp 与 COMPANION_SKIP_REAL_EMBED=1 后运行 .venv\Scripts\python.exe -m pytest -q --tb=short -rf。
  - 结果：首跑：1330 passed, 3 failed, 7 skipped in 1142.05s（19:02，1340 collected）。3 个 failed 全是旧媒体夹具仍假定图片能力继承主网关：test_learning_pages.py::test_native_media_tracking_recognition_and_speech、test_learning_pages.py::test_video_uses_owned_frames_and_persists_result、test_media_workspace.py::test_video_selected_frames_are_bounded_and_persisted。已按新要求将两文件的 pages/media_client 夹具显式配置独立 image_model/image_base_url/image_api_key，随后完整复跑两文件 16 passed（无产品代码改动在此后发生）。因完整全量需约 19 分钟，未在修正夹具后再整轮重跑；除这 3 项外其余 1330 passed/7 skipped 均在该最终全量进程内通过，失败项已单独复跑覆盖。完整日志摘要见运行输出与本节记录（过程日志文件在清理前已读取）。
- 迁移过程中发现并已修复的真实实现问题：
  1) strict early failfast 检查在 feed 循环内且 gather 后未置 failed_early（导致不能提前中止/语义不符）→ 已在 _strict_stream 修复并由 test_early_review 复测。
  2) strict 外层异常用无 snapshot 的 evidence_current 判定 stale，版本/位置变化被误判非 stale → 已改用异常 code=STALE_EVIDENCE 与证据当前性判定，输出 stale/sources=[]（test_fast_qa 复测）。
  3) strict 无证据/失败/成功/缓存分支缺少 webStatus/notices 透传 → 已补 base finish 及外层异常分支（T16 通过）。
  4) validate=T29 发现中文紧邻引用 [1] 不被旧 lookbehind 识别、[99] 不清理 → 正则改为 ASCII 字母数字边界并回归（中文紧邻 [1]/[99]）。
  5) 系统分类器把普通事实/规划题误当指南（法国首都在哪里、帮我安排复习计划等）→ 收紧实体/位置词/计划词分支，并补个人数据查询 guard 与 page 短追问（T21/T25/T26/法国首都在哪里通过）。
  6) strict stale 状态/early failfast、无资料无密钥失败文案、纯空白模型输出先发空 content 信封等细节已修；旧测试迁移成员报告的小问题 A/B 已处理并由 general_chat_format 复测。
- 未执行/无真实数据：Playwright 浏览器 E2E；真实联网/Tavily、Embedding、OCR、索引重建与生产数据上的质量评测；真实文本模型最小探测见 7.5（仅 deepseek-v4.1-flash 共 4 次调用）。

### 7.3 新旧同条件对照的边界（避免虚构）

- 用户在本轮后段授权仅使用 opencode go 的 deepseek-v4.1-flash 做真实 API 探测；已做 4 次最小调用（见 7.5），但未运行旧版本同条件对照，样本极小且单一来源，因此不能报告“新链路比旧链路快 X 秒/省 X 次调用”的线上对照数字；7.5 的耗时仅描述本轮新实现观测。
- 可确证的离线协议对比（由代码路径与受控验收断言得出，不代表真实时延/质量）：
  - 普通资料增强成功路径：旧默认可能包含生成 + early review/claims + 修复/回退 + 缓存查询；新默认仅 1 次文本生成（测试语义断言 single stream/generate；identity/问候/固定规则/工具 0 次），并另列必要的 embedding、web、Planner、suggestions 调用。T02/T04/T06/T14 等断言一次生成；T15 断言 web 关闭 0 次搜索；T18 断言搜索失败不重试/不额外生成；T13 断言 embedding 失败零重试。
  - 严格资料路径：仍为生成 + claims/整段审核（+必要时至多一次摘录修复），但无自动通用回退；T07/T08/T11 验证；不能声称严格路径更快。
  - 小涯：system 指南模型可用 1 次（generate）；模型失败本地确定性 0 次重试；not_found/ guide-not-found 0 次模型（T22/T24）；general 1 次流式收集（T21）。
  - Planner：仅显式多步触发；旧普通复杂措辞不再产生规划请求（T02/T03）；T26 显式只读 Planner 不写库。
  - 引用：旧把模型文本/来源列表宽松拼接；新通过程序过滤 cited IDs、越界删除、only cited sources、来源对象类型区分（T17/T29）；这不等于语义事实正确率，未做人工/真实模型引用正确性评测。
  - 缓存：augmented 0 缓存写/读；strict 重复问答可复用审核后答案且隔离策略/thinking/范围（T31）；旧 v1 不命中（版本升级）。
- 历史 12/04 真实诊断日志（如 test-results/diag-real-rag*.log）仅作旧链路背景，不是本轮新旧对照证据；本轮真实探测只覆盖新链路小样本（7.5）。

### 7.5 用户授权后的真实 API 最小探测（2026-12-19）

- 授权与边界：用户后段明确授权调用 API（尽量节省；仅 opencode go 的 deepseek-v4.1-flash）。探测脚本运行前断言 provider host 为 opencode.ai、model 为 deepseek-v4.1-flash、key 已配置，否则中止；未调用其他模型、Embedding/Tavily、OCR、图片或索引；未修改生产 .env；未输出密钥；探针脚本运行后删除。
- 方法：临时使用 Agent(DeepSeekProvider(load_config() 经内存替换预算/审核参数))，合成一条栈定义来源放入 context.library；不建平台库、不联网、不调用向量服务。共 4 次文本模型请求（1 + 2 + 1）。
- 结果：

| 探测 | 模型请求 | 总耗时 | 首正文 | tokens（prompt/output） | 关键结果 |
| --- | --- | --- | --- | --- | --- |
| augmented 资料增强 | 1 次流式生成（无审核/兜底/重试/缓存） | 4125.2ms | 3820.1ms | 700 / 28 | 9 个 content 分片，wire JSON 有效；真实回答引用 [1]；engine=augmented-rag，verification=sources-validated，semanticReview=not_run，sources=[probe-source-1]，sourceObjects 含真实来源 quote；0 notices；timings.modelCalls=1，embeddingCalls=0，webCalls=0。 |
| strict 仅资料 | 2 次（1 生成 + 1 整段审核） | 8854.4ms | 8853.8ms（审核后才发送正文，符合严格发布） | 2099 / 265 | engine=旧标签 deepseek，verification=reviewed-narrative，semanticReview=claims-and-prose；sources=[probe-source-1]；真实回答带 [1]；reviewCalls=1，repairs=0，无通用回退；首正文在审核完成后。 |
| deepThink=true + capability=enabled（仅探针内存注入） | 1 次流式 | 4291.1ms | 3599.5ms | 664 / 87 | 上游接受 thinking={type:"enabled"}；收到 135 字符 reasoning 事件后才出现 18 个 content 分片；deepThinkApplied=enabled；结果 engine=general-chat，sources=[]。 |

- 结论：在当前授权 endpoint/model 上，augmented 一次生成、strict 生成+审核后发布、带真实引用的 source 过滤、deepThink enabled 参数与 reasoning 输出都被真实调用验证；真实回答内容与来源一致（栈后进先出 [1]）。样本仅 3 个合成问题/1 条来源、共 4 次文本调用，不足以代表生产大样本引用语义正确率、时延分布或旧/新性能差异；Tavily/Embedding/OCR 等其他服务仍未调用。deepThink 能力已获得一次当前模型/网关的真实支持证据，是否将 AI_THINKING_CAPABILITY=enabled 写入 .env 需用户/管理员确认（考虑模型切换风险），本轮未改生产配置。

### 7.4 测试执行事故与合规声明

- 重要事故（如实披露）：tests_python/test_companion_knowledge.py 原有一个“opt-in”真实 embedding 测试仅在 .env 存在时执行；本机 .env 存在，首次运行该测试时触发了 1 次真实查询 embedding 请求（Qwen3-VL-Embedding-8B，4096维）。该测试没有文本模型生成/联网/索引重建。发现后已将该测试改为默认 skip（必须显式 COMPANION_RUN_REAL_EMBED=1 才运行），后续回归显示 skipped；该次调用结果未用于本报告的质量或性能结论。除此之外，在用户后段明确授权前，本轮未发起真实文本模型、Tavily/搜索、OCR/付费索引/部署请求；验收测试均为 mock/合成。授权后仅按第 7.5 节进行了 4 次 deepseek-v4.1-flash 最小探测，未调用其他模型/服务。
- 未读取或输出 .env 密钥值；未联网上传教材/私有资料/历史/账号；未 git 提交/推送/重置；未删除数据库、学习记录或清空用户数据；未自动重建全库向量。
- 临时 probe 目录/草稿在结束前清理（见第 9 节）。

## 8. 残留限制、风险与待授权事项

1. 真实 deepThink=enabled 已在当前 opencode go deepseek-v4.1-flash 最小探测中返回 reasoning 事件与正文（7.5），支持性得到一次真实调用确认；但 AI_THINKING_CAPABILITY 仍默认 unknown、本轮未直接改生产 .env；要让线上 deepThink 真正启用，需管理员确认模型/网关变更风险后在 .env 显式设置 AI_THINKING_CAPABILITY=enabled。未设置时仍会 disabled + notice。真实 Tavily 实时质量、生产数据引用语义正确率与大样本质量/时延未验证。
2. 图片聊天需显式配置独立视觉 provider（IMAGE_BASE_URL/IMAGE_API_KEY/视觉 IMAGE_MODEL）；当前生产 .env 若未配置则返回 IMAGE_MODEL_NOT_CONFIGURED（预期安全行为）。无课程资料图片路径仍走旧 general 的图片安全提示/账本路径，仅补充新状态字段；有资料走新 augmented；未改变原图片安全 guard。
3. Planner 的 search_materials 工具仍沿用其既有上下文（48 条预览）限制；常规固定 RAG/严格全授权召回已修。若后续要求 Planner 也全授权召回，需要扩展现有 MCP 上下文数据契约，本轮按技术方案作为过渡风险保留并记录。
4. 系统指南/主系统问题分类采用确定性规则；已覆盖 T20–T24 与主链路样本，但自然语言变体可能仍偶有误分。误分时普通问题应仍可由模型通用作答（无依据不编造），如发现具体样本可继续迭代规则；不能以关键词堆叠替代真实指南核实。
5. 前端未做真实浏览器 Playwright 实跑；现有 node 单测 94 通过与 Python 契约测试通过，但真实 CSS/交互/滚动、桌宠布局等需人工或授权浏览器验收。
6. 旧 /api/ai/stream 与旧 direct 路径不强制新 sourcePolicy/page/status 语义；仅为兼容保留。旧缓存行不删除但不再读取。若外部有调用方依赖旧默认 claims JSON，请迁移至 /api/agent/stream 新协议或 strict。
7. 测试环境 TMP 可写前提（第 2.2 节）；最终全量测试命令已带可写 TMP，避免误报 SQLite 错误。
8. 待授权/未测清单：真实 embedding 查询/索引重建、真实 Tavily 搜索、真实 OCR、真实图片生成、浏览器 e2e、部署冒烟、旧/新大样本同条件对照；本轮均未执行（仅完成 7.5 的 4 次授权文本模型最小探测）。

## 9. 清理与最终状态

- 结束前清理本轮产生的临时 probe 目录/草稿文件（.audit-lead*、xprobe-*、qdbg-*、qa-probe-*、companion-probe-*、.pytest-tmp 等，仅清理确认属于本轮的未跟踪临时项）；保留用户原始未跟踪文件 学涯Copilot_AI问答系统完整技术架构.md 与新交付报告/验收测试。
- 最终 git status/diff 核对见完成时记录；不提交、不推送。修改仅涉及问答链路、必要接口/状态/引用/测试/文档以及用户已有未提交改动的保留；未触碰无关业务。

## 10. 附录：验收矩阵索引（新增测试）

T01 身份问候本地；T02/T03 普通问答一次生成与非 Planner 复杂措辞；T04/T05 资料增强、代码例子与来源；T06 无资料通用；T07–T08 严格 claims/整段审核与 fail-closed；T09 >48 全授权召回；T10 跨课程隔离；T11 源版本/删除 stale；T12/T13 向量不可用与 embedding 失败降级且零重试；T14 默认 documentIds+联网课程同轮；T15 关闭联网 0 次；T16 strict 跳过联网提示；T17 双来源可区分同轮 prompt；T18 联网空/失败/未配置/超时区分；T19 私有原文/历史不发联网且不记日志；T20 小涯指南真实来源字段；T21 分类正负样本/Java 不误拒；T22 未知功能 not_found 不编造；T23 小涯 page/history 追问不跨课；T24 指南降级与 general 失败；T25 固定只读数据工具真实空结果；T26 显式 Planner 只读；T27 scope/followup/history/page；T28 渐进 SSE 无重复/draft；T29 假引用假 URL；T30 断流/取消/超时/输出预算；T31 缓存与 deepThink/范围/来源策略隔离；T32 token/考试锁新路径；T33 旧接口/legacy mode/图片真实不可用；T34 资料网页注入为数据；T35 推荐失败不阻塞。

报告结束。
