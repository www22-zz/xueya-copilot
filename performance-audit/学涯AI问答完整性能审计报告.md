# 学涯 AI 问答完整性能审计报告

- 日期：2026-12-20；依据《学涯 AI 问答性能审计执行计划》v1.0
- 性质：只诊断、只读审计。未改源码/配置/提示词/数据库/用户数据；未调用真实外部 Embedding/模型/OCR/搜索；未重启/干扰生产；未 commit/push/deploy。仅新增 performance-audit/。
- 证据等级：**实测**（本次只读测量或已有账本/日志/数据库直接支持）、**源码确认**、**合理推测**、**未确认**。

## 0. 摘要

### 0.1 三个核心问题

| 问题 | 回答 | 证据等级 |
| --- | --- | --- |
| Embedding 为什么 4～9 秒？ | 每次默认课程增强问答在检索阶段调用一次外部 Moark Qwen3-VL-Embedding-8B 查询 Embedding。12-19 四个与请求同窗的查询实测 4.03s、6.13s、7.63s、8.64s。同日全部 8B 成功调用（混合文档索引与查询）n=122，中位 7.82s、P90 17.53s；12:30 另有一次 51.98s unknown 异常值。 | 实测（账本+run 同窗）；总集合中位数不能当查询中位数。 |
| 本地检索为什么 7～9 秒？ | 同请求 retrieve 耗时减该请求 Embedding 调用耗时 = 本地净耗时 7.70 / 8.77 / 9.27 / 8.27s（4 个样本）。源码确认每问全量加载/校验 8 篇文档、696 个来源片段、19 个 artifact；再读全部文档，逐个读 518 个 4096 维向量（43.6MB JSON）并 normalize；还有重复 lexical、候选重读、public 178 来源等。 | 差值：实测；源码环节：源码确认；元件精确占比：未确认。 |
| 模型生成为什么 22～31 秒？ | 三个成功请求的模型 invocation 时长 22.21s、22.38s、31.26s；TTFT 4.05s、6.16s、5.61s；其后流式输出 16.2～25.7s，对应输出 847～1037 Token（观察约 33～64 tok/s）。当前增强路径仅 1 次文本调用，repairs=0、reviewCalls=0、semanticReview=not_run，无额外审核/修复调用。 | 实测（run timings+账本）；上游内部/网络拆分未确认。 |

正常成功请求的等待结构：**本地检索净耗时（约 7～9s）+ 一次外部 Embedding（约 4～9s）+ 一次模型流式生成（约 22～31s）**，基本串行；首屏正文约 15.9～22.7s 才出现（三个成功样本）。

### 0.2 其他关键事实

- **API 并发失败（实测+源码确认）**：12-19 10:58～11:00 UTC 5 个并发请求共用 4 个 API 槽；3 个在约 12.5～13.1s 后报 API_BUSY（modelCalls=0），2 个在模型调用中 unknown 后被中断。配置 api_slots=4、api_queue_timeout=12s；文本模型 acquire_wait 排队，Embedding/OCR 共用同一 api 资源；不是模型答得慢，是排队到超时。
- **重复/串行等待**：默认增强路径先 sources/lexical，再等待外部 Embedding，再 exact/fuse/重读/compress，全部同步串行；一个请求里 lexical 在 workflow 预处理、RagService.search、不足 limit 的 fallback 等多处可重复。查询 Embedding 无缓存、HTTP 客户端每次新建。每收到一个模型 content chunk 都在发布前调用 evidence_current 做同步逐来源复核（源码确认，次数/耗时未测）。
- **缓存覆盖不足**：默认 augmented-rag 成功路径不读 AnswerCache（仅 strict 与 _learning_stream 路径用）；文档向量缓存只省索引阶段，不省查询阶段加载/规范化；查询 Embedding 不缓存；GuideKnowledge 有进程内索引缓存但不覆盖课程 RAG。不能把存在缓存当作当前慢路径命中。
- **样本限制**：DB 共 70 个 run（69 有 timings）跨 10-19～12-19，混合旧版本/旧 route/旧模型；当前默认增强路径成功样本只有 3 个，恰好对应用户反馈的冒泡、C++追问、最小生成树。统计仅描述，**无统计代表性**。

## 1. 审计基线（阶段一，通过阶段门）

- 日期/系统：2026-12-20 00:17 +08:00；Windows NT 10.0.26200.0；根目录 C:/Users/12638/Desktop/web。
- Git：branch codex/fix-learning-load-acceptance；HEAD e38871dc5009e6e579c282c957f9165ac3801540；审计开始 status 194 行（171 modified、21 untracked，均为既有未提交改动）。未执行写工作区 Git 命令。
- 生产：127.0.0.1:4173，PID 44796，启动 2026-12-19T23:28:51+08:00；health ok=true、engine=deepseek、model=deepseek-v4.1-flash、instanceId=3bc48a40-d431-4b2f-ac82-9443492ff3f0；uiBuild=2026-12-19-learning-load-2；ragGeneralFallbackEnabled=true；catalogEnabled=true。未重启/停止/写入。
- 数据：.xueya-data/workspace.sqlite 504,881,152 bytes；WAL 2,781,032 bytes（最后写入 2026-12-19 22:29:15 本地）。只读连接 mode=ro + query_only=ON。
- 生效配置（脱敏）：文字 deepseek-v4.1-flash / https://opencode.ai/inference/go/openai/v1 / key 已配置；run_timeout=300s；answer_output_tokens=3072；max_output_tokens=4096；api_slots=4；AI_RUN_MAX_MODEL_CALLS=16；thinking 能力 enabled；AI_RAG_GENERAL_FALLBACK=1；agent_planning_enabled=true。Embedding：moark-qwen / Qwen3-VL-Embedding-8B / https://api.moark.com/v1 / 4096 维 / revision=1 / timeout 默认 45s / key 已配置；Rerank 未配置；OCR：moark-mineru / MinerU2.5-Pro / https://api.moark.com/v1 / timeout 60s / key 已配置；Tavily key 已配置。共享回退 .env.team-embedding 不存在。
- 配置优先级（源码确认）：backend/xueya/config.py:120-169 load_config() 先 os.environ 再 .env 默认，环境变量优先；RAG 在 rag_http.py:39-62 configured_service() 合并 {**read_env_file(.env), **os.environ}，仅 RAG_EMBEDDING_API_KEY 为空且共享开关未关时才读 .env.team-embedding。当前无 OS 覆盖。
- 数据/日志位置：DB revisions(run/checkpoint)、invocations、meta；.xueya-data 的 launcher/quick-start 日志；test-results/final-acceptance-2026-12-19、storage-cache-perf-2026-12-19、streaming-ux/reliability-2026-12-19；历史真实诊断 test-results/diag-real-rag2.log（2026-12-04 fast-qa 旧路径：两次 total 9.21s/18.52s，retrieve 仅 94.57/84.82ms，generate 8.87/18.26s，modelCalls 1/2，第二次有 evidenceReview 2,487.73ms；不可混入当前默认路径）。
- 历史性能截图对应关系：无原始请求 ID/前端 HAR/点击时间。按 run 时间与问题文本匹配，可对应 22:05:05 冒泡排序、22:05:52 C++追问、22:27:37 最小生成树到 /api/agent/stream 的 augmented-rag run（见第 3 节）；严格请求 ID 一一对应为合理推断；点击→发送→浏览器渲染耗时未确认。
- 边界：未测上游内部耗时/网络分段；未在生产注入 span；未运行可能写数据/外部调用的测试；未测浏览器实际绘制、小涯真实耗时。

## 2. 真实链路（阶段二）

### 2.1 主 AI 助手（当前正常课程问答）

1. 前端 app.js askInline()（约 :68-75）调 chatService.stream(workflow:true)；chat-service.js:252-358 组装后 POST /api/agent/stream（:264-266）。
2. backend/xueya/app.py:140-158 同源/Host/token/登录校验；:266-297 api() 对 agent/stream 调 agent.workflow(value)；SSE 用 ClosingStreamingResponse（:29-36），Cache-Control:no-store、X-Accel-Buffering:no。
3. agent.py:142-163 bounded_stream 创建 ResponseTiming（qa_latency.py:26-95），记录阶段、modelMs、first_token、first_content、usage；完成时把 result.timings 写 run revision，异常时 finally 写 interrupted/partial revision（:398-486）。
4. workflow（:398-486）：normalize_context；current_library（:237-246）全量读 documents/sources，可选 lexical 初始命中（:446-453）；mode=ask 走 policy_stream，否则 with_general_fallback/_learning_stream（:337-356）。
5. policy_stream（:934-1343）：身份/问候（:975-989，无检索/模型）；系统指南（:992-1039，GuideKnowledge，不经课程 RAG）；计算/Planner/固定学习（:1041-1104）；**默认资料增强**（:1106-1291）：mark retrieve → _retrieve_full（:532-621）→ 可选 webSearch（:1138-1185 Tavily）→ Q.augmented_messages（qa_policy.py:288-310）→ model.stream 一次（:1242-1266）→ sanitize_citations + finish（:1274-1291）。
6. 检索：_retrieve_full → ScopeAdapter.search（rag_scope_adapter.py:381-419；private + public libraries）→ RagService.search（rag_service.py:358-421）：sources（:242-263）、lexical（:365）、vector eligibility（:366-383）、embedding（:382）、exact cosine（:383）、fuse/preserve（:390-406）、top 候选 re-read（:407-412）、compress（:415）；不足 limit 时 agent.py:567-584 再 lexical fallback。默认 limit=4、budget=9000（:539-540）。
7. SSE：workflow（retrieve running/completed、generate running、validate completed）→ content → done（timings）；前端 chat-service.js:288-344 解析；app.js:368-411 经 XueyaChat.createStreamReveal 平滑显示（chat-service.js:443 起；20fps、base 64cps、max 190cps、backlog 80）。

~~~mermaid
flowchart TD
  A[前端 askNow/askInline] --> B[POST /api/agent/stream]
  B --> C[app.py api + auth]
  C --> D[Agent.workflow 预处理 current_library/lexical]
  D --> E{mode=ask?}
  E -- 是 --> F[policy_stream]
  E -- 否 --> G[with_general_fallback / _learning_stream]
  F --> H{身份/问候}
  H -- 是 --> H1[本地结果，无模型/检索]
  H -- 否 --> I{系统指南/Planner/计算/学习}
  I -- 指南 --> I1[GuideKnowledge.search；可能 guide Embedding]
  I -- 否 --> J[mark retrieve；_retrieve_full]
  J --> K[ScopeAdapter.search: private + public]
  K --> L[RagService.search: sources/lexical/vector eligibility]
  L --> M[外部 Embedding 1 次；Qwen3-VL-Embedding-8B]
  M --> N[exact/fuse/compress；top24 re-read + top4 校验]
  N --> O{证据是否足够}
  O -- 不足 --> O1[lexical fallback]
  O -- 足够 --> P[可选 webSearch]
  P --> Q[augmented_messages 构造 Prompt]
  Q --> R[模型 stream 1 次；deepseek-v4.1-flash]
  R --> S[每 content chunk 前 evidence_current 复核]
  S --> T[SSE content；firstContentMs]
  T --> U[sanitize + done timings]
  U --> V[前端 SSE + createStreamReveal 显示]
~~~

当前默认增强路径不读 AnswerCache；严格模式 _strict_stream:1345-1510 与 _learning_stream:1512 起才读。最新成功样本无 semantic review/repair。

### 2.2 小涯（Xiaoya）

- 前端 study-companion.js:91-100 组装 question/history/courseId/page → app.js:81-107 askCompanion() → POST /api/learning/space/companion/chat。
- 后端 companion_api.py:388-401 companion_chat + authorize（:381-386）；is_system_question（:397）分支：
  - 系统指南 _system_reply（:211-291）：GuideKnowledge（_knowledge :103-117）→ knowledge.search(:224；GuideKnowledge 首次 ensure_loaded 通过线程加载内存索引 companion_knowledge.py:280-301；_vector :356-381 在 identity 匹配时调 embed_query 一次外部 embedding；同时 lexical）→ provider.generate 1 次（:250-253，timeout=45，max_output=1200）→ 清洗返回 JSON；模型不可用降级 local-guide。
  - 一般 _general_reply（:309-365）：无检索/无来源；provider.stream 1 次（:321-327，timeout=45），服务器累计完整 answer 后返回 JSON。
- **小涯是普通 JSON 非 SSE**：前端等完整响应后 onUpdate（app.js:96）；失败才退回 askInline（app.js:101-105）。首次可见正文=完整响应到达，无逐字输出。小涯请求不写 run/timings，无生产耗时实测。
- 不同索引：小涯用 GuideKnowledge 的 materials/system-guide 索引（进程内缓存）；主助手课程用 RagService/ScopeAdapter 的 SQLite entities/vector 索引；二者不能混为同一套。小涯一般问题不走课程点检索。

~~~mermaid
flowchart TD
  U[小涯发送] --> A[app.js askCompanion POST /companion/chat]
  A --> B[companion_api companion_chat + authorize]
  B --> C{is_system_question}
  C -- 是 --> D[_system_reply + GuideKnowledge.search]
  D --> E[guide embedding 1 次 + lexical]
  E --> F{模型可用且有命中}
  F -- 是 --> G[provider.generate 1 次 JSON]
  F -- 否 --> H[local-guide 降级 JSON]
  C -- 否 --> I[_general_reply]
  I --> J[provider.stream 1 次，服务器收完 JSON]
  G --> K[前端收到完整响应后 onUpdate；无流式]
  H --> K
  J --> K
  K --> L{companion 失败}
  L -- 是 --> M[退回 askInline 主助手路径]
~~~

| 路径 | 课程 Embedding | 课程 sources/vector | Guide | 模型调用 | 审核/修复 | 缓存/流式 |
| --- | --- | --- | --- | --- | --- | --- |
| 主助手身份/问候 | 无 | 无 | 无 | 0 | 无 | 本地 |
| 主助手系统指南 | guide 查询 embedding | 无（Guide 索引） | 有 | 1 generate ≤1200 | 无 | Guide 内存索引；stream |
| 主助手默认增强 | 1 次（常） | 全量 sources + 518 向量 | 否 | 1 stream | repairs=0/review=0 | 无 AnswerCache；SSE + reveal |
| 主助手严格 strict | 1 次（同检索） | 同 | 否 | 多次（claims/prose review 等） | 有 | AnswerCache（满足条件）；SSE |
| 主助手 Planner/学习 | 视子路径 | 视子路径 | 可能 | 多次，受预算 | 视子路径 | _fixed_learning_stream:771；无最新正常样本 |
| 主助手 fallback | 初次可能检索 | 视触发 | 否 | 可能 1～2 次；fresh_connection timeout=90 | 视 | _learning_stream 有缓存；历史 general-fallback 不能代表当前 |
| 主助手联网 | 同检索，另 Tavily | 同 | 否 | 1 + Tavily | 视来源 | 当前无最新样本 |
| 小涯系统指南 | guide embedding | 无 | 有 | 1 generate ≤1200 | 无 | 非流式 JSON |
| 小涯一般问题 | 无 | 无 | 无 | 1 stream（服务器收完） | 无 | 非流式 JSON |

## 3. 性能数据证据表（阶段三）

### 3.1 样本与限制

- 数据源：SQLite revisions 最新版本（70 run；69 有 timings）+ 同库 invocations + meta invocation-context；只读。run startedAt 从初始 revision 恢复（最终 revision 不总带它）。
- 最近目标账号 account-4654... 有 18 run；最新 8 个（2026-12-19 14:05～14:27 UTC，即本地 22:05～22:27）含 4 成功、3 中断、1 本地；重点分析三个用户反馈问题。样本小，仅描述事实。
- 异常值：12:30 Embedding unknown 51.98s、模型 unknown 106.25s 后中断；10:58～11:00 并发 API_BUSY/中断；22:27 最小生成树首内容后约 75s 无完成、用户中断。
- 没有前端点击时间、浏览器 trace、请求 ID 与逐段服务端关联；只能通过 run 时间、checkpoint、invocation 时间与问题文本对到同一请求。

### 3.2 四个请求时间线（ms，相对 run 开始；UTC 2026-12-19；实测）

| 指标 | 22:05:05 冒泡排序 run-fbb7139f（成功） | 22:05:52 C++追问 run-9464d69a（成功） | 22:27:37 最小生成树 run-1574ccab（中断） | 20:28:15 样本 run-2e2a533b（成功） |
| --- | ---: | ---: | ---: | ---: |
| route / engine | augmented-rag / augmented-rag | augmented-rag / augmented-rag | augmented-rag / 无完成 | augmented-rag / augmented-rag |
| totalMs | 36,014.3 | 48,414.7 | 100,904.8（中断时） | 40,836.4 |
| retrieve 阶段 | 11,730.1 | 14,902.1 | 17,909.1 | 15,898.9 |
| Embedding 开始相对 run | 6,968 | 7,867 | 8,394 | 7,508 |
| Embedding 调用时长（账本） | 4,025 | 6,130 | 8,641 | 7,627 |
| 本地检索净耗时 = retrieve − embedding | 7,705 | 8,772 | 9,268 | 8,272 |
| generate 阶段 | 22,404.8 | 31,403.2 | 80,764.4（被中断） | 22,964.2 |
| 模型开始相对 run / 时长 | 11,871 / 22,214 | 14,973 / 31,263 | 18,015 / 80,704（unknown） | 16,452 / 22,383 |
| TTFT（首 token − 模型开始） | 4,050 | 5,606 | 7,670 | 6,155 |
| firstModelTokenMs / firstContentMs | 15,920.9 / 15,946.3 | 20,579.4 / 20,635.3 | 25,685.0 / 25,773.0 | 22,607.3 / 22,705.5 |
| promptTokens / outputTokens | 2,497 / 988 | 3,535 / 847 | 0 / 0（未写回） | 1,220 / 1,037 |
| modelCalls / repairs / reviewCalls | 1 / 0 / 0 | 1 / 0 / 0 | 1 / 0 / 0 | 1 / 0 / 0 |
| 首 token 后模型流时长 / 观察 tok/s | 18.16s / 54.4 | 25.66s / 33.0 | 未完成（unknown） | 16.23s / 63.9 |
| 结果 | 成功；首正文 15.95s | 成功；首正文 20.64s | 首正文 25.77s 后约 75s 无完成；用户中断 | 成功 |

注：20:28 行标签匿名 Q-8324。数据来自 DB timings + ledger，不是浏览器实测。22:27 模型调用 80.7s 但默认参数 timeout=60s（provider.py:184），为什么 60s 未先超时未确认。

### 3.3 并发失败样本（实测）

12-19 10:58～11:00 UTC 多个 run 重叠：run-301805af、run-f71448f8、run-88de018e 等 3 个 general-chat-unavailable / API_BUSY；retrieve 51,996 / 31,952 / 7,539ms，generate 12,567 / 12,617 / 13,070ms，modelCalls=0，prompt/output=0。run-3de6c063、run-5f007761 等在模型调用中 unknown 后中断（模型 60.4s / 63.6s；firstContent 23.51s / 70.63s）。源码：api_slots=4；文本模型 provider.py:35-38 acquire_wait('api', 12s)；Embedding 的 rag_api.py:102 共用同一 api 资源；超过 4 槽的文本调用等待约 12s 后 API_BUSY，与 generate 12.5～13.1s、modelCalls=0 一致。逐请求队列 span 未记录。

### 3.4 历史分组（背景，不作当前代表性）

| route/status | n | totalMs 中位(范围) | retrieve 中位 | generate 中位 | modelMs 中位 |
| --- | ---: | ---: | ---: | ---: | ---: |
| augmented-rag/succeeded | 3 | 40,836 (36,014–48,415) | 14,902 | 22,965 | 22,378 |
| augmented-rag/interrupted | 8 | 95,628 (70,929–167,120) | 21,410 | 64,121 | 62,301 |
| augmented-rag/failed | 3 | 46,554 (22,932–66,765) | 31,952 | 12,617 | 0 |
| fast-qa/succeeded（旧） | 16 | 38,870 (9,493–69,173) | 1,201 | 26,049 | 26,009 |
| general-fallback/succeeded（旧） | 20 | 39,107 (4,688–133,596) | 572 | 7,895 | 34,172 |
| general/succeeded（旧） | 4 | 12,054 (6,080–18,565) | 无 | 11,860 | 11,845 |
| local-conversation/succeeded | 4 | 1,946 (1,706–2,083) | 无 | 无 | 0 |

全部分组见 performance-audit/data/performance-data.json。

### 3.5 Ledger 级分布（实测；全历史混合）

- 文本模型：mimo-v2.6-flash succeeded n=179，median 8,306ms，p90 32,403；deepseek-v4.1-flash succeeded n=7，median 21,815ms，范围 1,720–31,263ms；deepseek unknown n=8，median 62,305.5ms（60,277–106,251）。deepseek 的 7 个成功中 3 个为三个用户请求（22.2/22.4/31.3s），其他包含不同模式/时点，不能混算均值。ledger provider 字段在改名前的历史行仍显示旧适配器名，不是当前模型名。
- Embedding：Qwen3-VL-Embedding-8B succeeded n=122，median 7,818ms、p90 17,546ms、max 45,818ms（**混合索引批与查询**）；unknown n=6（含 51,983ms）。Qwen3-VL-Embedding-2B 历史 n=13（median 5,469ms）。不能把 7.8s 全算查询；四个同窗 query 调用 4.03/6.13/7.63/8.64s 是实测查询值。
- 无自动重试：rag_api.py:98-135、provider.py invocation 均无重试；unknown 直接进账本。

## 4. Embedding 专项

- 服务/模型/端点/维度/超时：见第 0、1 节。QwenEmbeddingProvider（rag_moark.py:19-39）POST /embeddings，文档批 ≤16、查询 1 条，dimension=4096，返回 float 后 normalize（rag_search.normalize）。
- 何时调用：默认增强 RagService.search:366-383 先计算 eligible；本次 account-4654 private 有 518 个匹配向量（696 active source 中），eligible 非空，调用 1 次。eligible 为空则警告 VECTOR_INDEX_UNAVAILABLE 降级不调用；API 异常降级 VECTOR_API_UNAVAILABLE。小涯/主助手系统指南在 identity 匹配时另调 1 次 GuideKnowledge._vector；小涯一般问题不调用；默认课程问题不调用 guide。
- 查询向量**无缓存**；每次查询重新请求；无连接池复用：ApiClient.invoke 每次新建 httpx.AsyncClient（rag_api.py:122），带 Bearer 头，无 keep-alive 复用、无自动重试；timeout 默认 45s。
- 本地 vector eligibility 在外部调用之前（先遍历 518 个向量 43.6MB、normalize，再 await embed）；所以本地 7～9s 与 Embedding 4～9s 是串联，而非重叠。
- 查询入参规模（实测账本）：prompt_tokens 29、29、30（三个用户请求）、49（20:28）；历史还有 70、75 等；索引批次更大，混合在 122 条 8B 里。
- 耗时异常与原因：12:30 的 51.98s unknown、历史查询 24～41s；当时有其他并发 API 占用、上游长尾/网络等原因**未确认**；账本不记录网络/TTFS/服务端处理，不能拆分。连接复用的潜在收益：源码确认每次查询新建客户端、DNS/TCP/TLS 的可能性；收益大小未测；不能声称 4～9s 的固定比例来自建连。

## 5. SQLite、本地检索、文档加载专项

### 5.1 数据库事实与访问

- SQLite 3.51.0；WAL；page_size=4096；page_count=123,314（约 504.9MB）；WAL 2.78MB；最后业务写 12-19 22:29:15+08:00。entities 9,432；revisions 14,919；invocations 357；knowledge_nodes 489；workspaces 2。
- 当前账号 active：document=8（592KB）、source=696（582KB）、vector=678（51.95MB data）、artifact=19（309KB）、vector rows 含旧身份/不可匹配。public owner local-user active：document=2、source=999、vector=178（7.83MB）、artifact=10；其中平台公开文档 栈与队列知识库.md（fileHash 7a36... 在 KNOWN_PLATFORM_HASHES，178 sources，embeddingIdentity 为旧 2B）会进入 public library 的 sources/lexical，但其向量对当前 8B identity 不匹配，不参与向量分数；另一个 PDF 非 platform 文档，不加入 public library。
- Repository：read()（repository.py:55-60）每次 require_course SELECT + entities PK SELECT + json.loads；all()（:76-79）SELECT * WHERE user/course/kind/deleted=0 ORDER BY id + 全量 json.loads；put()（:62-74）upsert entities 并每次写完整 revisions（:73），事务嵌套（database.py:51-66）；synchronous=FULL、foreign_keys=ON、busy_timeout=5000（database.py:24-27）。
- Database 是单连接+RLock+同步 sqlite3（database.py:14-49），所有 DB/JSON 工作直接在事件循环线程，会阻塞其他异步工作。
- EXPLAIN QUERY PLAN：all_documents/all_sources 使用 sqlite_autoindex_entities_1（user_id=? AND course_id=? AND kind=?）；vector/meta 用 PK 查找；未发现主查询缺索引全表扫描。**瓶颈是每次取回/解析/校验的全量数据与重复，不是缺少索引。** revisions 无界增长是存储/维护议题，非当前单问主耗时。
- 配置默认值：api_slots=4；api_queue_timeout=12；answer_cache_ttl=86400；run_timeout=300；answer_output_tokens=3072。

### 5.2 每问重复工作（源码确认 + 部分实测）

1. workflow 预处理（agent.py:398-486）：current_library（:237-246）全量 documents/sources（private 696 + public 178，约 874 个 source 对象），有指代时 :446-453 再做 lexical；计入 total，不全在 retrieve phase。
2. ScopeAdapter.search（rag_scope_adapter.py:381-419）：先 private RagService.search；因 account-4654 user_id ≠ platform.user_id（local-user），还遍历 public_libraries 再执行 public rag.search（178 来源）；合并去重后对最多 4 条 validate_citation。
3. RagService.search（rag_service.py:358-421）：
   - sources()（:242-263）：repo.all(document)、repo.all(source)，逐 source 比对 documentRevision/activeArtifact，缓存每文档 artifact 后 _check_source（:278-284：扫描 blocks、hash check、切片/quote/textHash/fileHash 校验）；当前 private 696 条都保留；public 还有 178。
   - lexical（:365）：对 696 条全量词法评分；只读实测约 395～398ms/次；源码显示 workflow/检索/fallback 多处可重复。
   - 向量 eligibility（:366-383）：再次 repo.all(document)（:370）；遍历全部 source 检查 embeddingIdentity；对 518 个匹配 source **逐个** repo.read vector（:374，每次 require_course+SELECT+JSON 解析约 44KB 的 4096 维向量），校验 identity/textHash、normalize（:375-376）。只读一次实测：518 条/43.6MB、SELECT+JSON 1,216.8ms、normalize 736.5ms、合计 1,953.4ms。
   - await embedding.embed（:382，一次）；exact cosine（:383；518×4096 合成向量只读实测 210.6ms）；fuse/preserve（:390-406）；top24 候选逐个 self.read（:407-412；再走 source/document/artifact/_check_source；只读实测 2.2ms）；compress（:415；0.2ms 于该样本）。
   - 若 evidence<limit，agent.py:567-584 再做 lexical over authorized；本次三个用户请求是否触发未记录（结果不存 retrieval 数量），不能断言。
4. 生成期间：每 content chunk 发布前 evidence_current（agent.py:1257）同步逐 source 复核（:274-304 + evidence_snapshot :262-272）；最后 :1272 再复核。这属于模型流式期间耗时，不是 retrieve phase。
5. 额外同步：evidence_snapshot/current、source_details、checkpoint/run revisions 写入（FULL 同步）；本次未逐段计时。

### 5.3 只读基准 vs 生产差值

scripts audit_local_readonly.py / audit_local_followon.py（SQLite mode=ro + 纯函数，无网络、无写 DB、单次进程）结果：

| 环节 | 实测 |
| --- | ---: |
| document/source/artifact JSON 装载 | 10.7 / 16.6 / 4.9 ms |
| 696 source 过滤与 _check_source | 8.6 ms |
| lexical（696 条） | 398.0 ms |
| vector eligibility 518 条（SELECT+JSON 1,216.8 + normalize 736.5） | 1,953.4 ms（43.6MB） |
| 再次 lexical（重复成本参考） | 335.6 ms |
| top24 重读/校验 | 2.2 ms |
| compress + top4 校验 | 0.2 + 0.2 ms |
| 合计（含重复 lexical 宽口径） | 约 3.3s |
| exact cosine（仅运算量） | 210.6 ms |

生产 derived 本地净耗时 7,705/8,772/9,268/8,272ms，比只读基准 3.3s 高约 4～6s。差额精确来源 **未确认**；可能因素（合理推测）：生产事件循环/DB 锁/GC/后台任务竞争、public 178 来源与 ScopeAdapter 重复、独立脚本冷热/内存状态差异、并发 API/模型请求、未复现的 per-chunk 复核（属生成阶段）。**不能用 3.3s 代替真实占比，也不能把差额归给单一函数。** 下一步需隔离 span（第 10 节）。

### 5.4 文档同步与复用

- 主助手每问重新全量 sources() 校验、lexical、读全量向量矩阵；未发现按 corpus revision 缓存的 source/lexical/vector 矩阵；请求内 sources 校验结果未复用于 top24 re-read；每次 vector loop 重新 repo.all(document)，未缓存 normalized 向量矩阵。
- 相反 GuideKnowledge._loaded 进程内只 load 一次（companion_knowledge.py:280-301），但 guide 查询向量不缓存。
- 未发现跨请求 lexical/query embed/source validation 缓存；cache 命中只对 strict/_learning_stream 答案或 guide index 有效（第 7 节）。

## 6. 模型生成、Token、调用次数

- 成功正常 enhanced run：modelCalls=1、repairs=0、reviewCalls=0、semanticReview=not_run；仅一次 self.model.stream（agent.py:1242）。输出结束只做本地 sanitize_citations（:1274），无额外审核/修复模型。三个用户请求都在 3072 输出上限内（988/847/1037 tokens）。
- 历史 fast-qa/general-fallback/strict 路径可能有 2+ 次模型/审核：例如历史 diag-real-rag2 第二次 modelCalls=2、reviewCalls=1；当前 default 成功路径不适用。
- Prompt：augmented_messages（qa_policy.py:288-310）拼 BASE_SYSTEM_PROMPT（:14）+ MAIN_ROLE_PROMPT + AUGMENTED_SOURCE_RULES，加 user 边界说明与 JSON（question、最近 8 条 history/每条最多 5000 字符、sources、webSearch、notices、taskContext）。实测 prompt tokens：1,220 / 2,497 / 3,535；输出 1,037 / 988 / 847；modelMs 22.4 / 22.2 / 31.3s；TTFT 6.16 / 4.05 / 5.61s。输出长度相近但耗时差 9s，说明上游吞吐/承载/连接/推理长度等未测变量存在；不能仅据 token 做线性归因。
- 首 token 后输出速度估算：54.4 / 33.0 / 63.9 tok/s；计算方式为 outputTokens / (model invocation duration − TTFT)，非账面 provider tok/s，含流式传输与客户端处理，应视为观察值。模型总时长主要是流式阶段（16.2～25.7s），非首 token 前的 4～6s；TTFT 也是显著成本。
- 超时与异常：provider.stream 默认 timeout=60s（provider.py:184）；22:27 调用持续 80.7s 才被用户中断，与 60s 预期不一致，**未确认**；12:30 模型 unknown 106.25s（Embedding 51.98s 后首 token 54s、用户中断）；无自动重试/续写；中断后 run 状态 interrupted、usage=0、prompt/output=0。
- 每 content chunk 证据复核：agent.py:1257 在每次 yield content 前调用 evidence_current，内部逐源多次 repo.read + validate_citation + evidence_snapshot（:274-304、:262-272）；源码确认每 chunk 都会走，chunk 数未记录，耗时未单独实测。可能加重流式阶段/竞争，但不能断言 22:27 或 22:05 长尾由它造成。

## 7. 缓存机制

| 机制 | 键/范围 | 覆盖与命中 | 失效/问题 | 证据 |
| --- | --- | --- | --- | --- |
| AnswerCache | answer-cache:fingerprint[user,course,PROMPT_VERSION,question,mode,evidence_version,model,history,variant]；TTL 默认 86400s | **仅 _strict_stream（agent.py:1380-1400）与 _learning_stream（:1732-1747，非 ask fallback 路径）**；默认 augmented-rag 成功路径没有 get/put；需无 webSearch/无 calculated、非 unavailable、有 sources、ttl>0；命中前 evidence_current 校验 | 证据版本/model/prompt/history 变化生成新 key；过期回退生成；仅保存 KEEP 字段；当前 meta 有 4 条历史 answer-cache:*，最近默认 run cacheHits=0 | 源码确认+meta 查询；无最近 strict 命中样本 |
| 文档向量缓存 | vector entity PK：vec-fingerprint(identity+quote)[:56] | 仅索引阶段复用；同 identity+quote 跳过外部；**查询每次全量读取 518 个向量、43.6MB + normalize，无归一化矩阵缓存**；查询向量不缓存 | identity 含 URL/model/revision/dimension/adapter；quote 改则 miss；旧 2B 不匹配不算；无查询结果缓存 | 源码确认+只读基准 1.95s/43.6MB |
| GuideKnowledge 内存索引 | _loaded dict（manifest/rows/matrix，materials/system-guide） | 首次 ensure_loaded 以线程 load_index；之后所有 guide（主助手系统指南+小涯）共享进程级实例；identity 匹配时每次仍外部 guide query embedding，无 query vector cache | 无 TTL；索引文件变化需新进程/重载；不覆盖课程 RAG | 源码确认；无小涯/guide 生产耗时记录（未确认） |
| 文本模型 HTTP 连接池 | DeepSeekProvider._shared_client；host lifetime（provider.py:121-138） | 正常增强路径可复用；fallback 有 fresh_connection=True（agent.py:315） | 连接池按 host/loop、max_connections=api_slots | 源码确认；重连次数未测 |
| Embedding HTTP 连接 | ApiClient.invoke 每次 new httpx.AsyncClient（rag_api.py:122） | 无 keep-alive 复用 | 每次可能 DNS/TCP/TLS 固定延迟，占比未确认 | 源码确认 |
| API 资源/并发 | platform.resources api 4 槽；api_queue_timeout=12；AI_RUN_MAX_MODEL_CALLS=16 | 文本模型 acquire_wait；Embedding acquire 同一池；并发样本中 12.5～13s 后 API_BUSY | 释放后重用；无自动重试 | 源码确认+实测失败样本 |
| 前端资源/工作区缓存 | IndexedDB browser-cache/workspace store、localStorage、SW 静态资源缓存（reliable-v44） | 覆盖页面/工作区加载、静态资源；不缓存后端回答正文 | 前端版本/owner 隔离；本次未重测命中/命中率，不能算入问答延迟收益 | 前轮实现/既有测试记录；本次未测 |
| Provider prompt cache | 未发现本地控制/记录 | 是否有上游 prompt/KV cache 未确认 | 未确认 | **未确认** |

结论：慢路径中，文档向量缓存只改善索引，不改善查询；查询 Embedding、检索结果、答案正文（默认 augmented-rag）都无跨请求缓存；答案缓存仅 strict/_learning_stream 路径。未测任何真实命中率/节省率，不能声称缓存已提升这些请求。

## 8. SSE 与前端实际体验

- 服务端 /api/agent/stream 是 SSE（app.py:289-297），workflow→content→done；关闭任务生成器；响应头 no-store、X-Accel-Buffering:no。firstContentMs 是服务器计时里的 content 事件时刻，不是浏览器 paint。
- 实测成功样本 firstContentMs：15,946 / 20,635 / 22,706ms；对应首模型 token 15,921 / 20,579 / 22,607ms；done totalMs 36,014 / 48,415 / 40,836ms。即首正文约 16～23s，完成后又有约 20～28s 后续流；22:27 首正文 25.77s 后约 75s 无 done，用户中断。
- 前端：chat-service.js:252-358 fetch + SSE 解析；content 更新 parsedAnswer/onUpdate；reasoning 独立；done 收尾；流断裂且有内容时返回 partial（:345-356）。app.js:368-411 用 createStreamReveal 平滑（chat-service.js:443 起；20fps、base 64cps、max 190cps、freeBacklog 80），final 时 drain/snap；reduced-motion 跳过。该平滑是感知延迟，不是服务端推理时间；本次未测视觉完成时间。
- 小涯无 SSE：companion 返回完整 JSON；前端完整响应后 onUpdate（app.js:96）；等待“正在思考/检索系统百科”；首次可见正文=整段完成。无小涯生产耗时数据→未确认。
- 超时/取消：前端 streamTimeout 240s（chat-service.js:151）；run timeout 300s；provider 参数 60s；22:27 模型调用 80.7s 与实际超时不符，未确认。无自动重试；partial/取消行为有既有测试记录，本次未重跑。

## 9. 性能瓶颈与优化候选（阶段九；仅建议，未实施、未测收益）

### P0：已证实的重大性能问题

1. **每问重复全量 sources/lexical/vector 装载，致本地净 7～9s**。证据：四个请求实测差值 7.7/8.8/9.3/8.3s；rag_service.py:242-263/358-421；agent.py:237-246/446-453/532-621；只读基准 518 向量/43.6MB、load+normalize 1.95s、lexical 0.4s、重复 lexical 0.34s。候选：按 user/course/corpus revision 缓存只读 source 视图、lexical 索引与 normalized 向量矩阵，按证据/实体版本失效；请求内复用 sources/artifact 校验结果；消除重复 lexical；保留 exact/fuse/preserve/compress/citation 语义与 evidence_current。先用第 10 节确认 4～6s 差值来源；实施前用准确率/隔离/引用测试验证不退化。
2. **每问串行等待一次外部查询 Embedding（成功 4.0～8.6s），无 query cache、无连接复用**。证据：账本同窗实测；rag_api.py:98-135/122；rag_service.py:382。候选：共享 httpx.AsyncClient/keep-alive 复用；对同 query+identity 做有界缓存（键含 query rewrite 文本/模型 identity/规则版本；TTL/失效规则）；在排序与证据等价前提下让本地 lexical 与外部 embedding 并发；不得用缩小维度/换低精度模型换速度而不做准确率评估。收益未测。
3. **上游模型生成是最大单项（22～31s；TTFT 4～6s + 流输出 16～26s），默认路径 1 次调用无 repair 冗余**。证据：三个成功 run timings + 同窗 ledger；prompt 1220～3535、输出 847～1037 tokens。候选：先补 provider 侧 TTFT/流式间隔与请求追踪，区分上游网络/推理/流节奏；在不降低引用、审核、答案完整性的前提下评估模型路由、输出预算或 prompt 精简；本轮不建议直接削减规则/来源。收益未测。

### P1：证据较强、优先验证

4. **每 content chunk 的 evidence_current 同步全量复核**（agent.py:1257 + :274-304 + :262-272）。不直接删除：改为请求级 evidence 版本/快照 token O(1) 检查（写入/发布修订时递增版本），只在异常/最终发布前做完整校验；同请求缓存 artifact；需要回归 STALE_EVIDENCE/并发修订测试。精确收益未测。
5. **API 槽共享与 12s queue timeout 导致并发 API_BUSY**（实测 3 失败；api_slots=4、api_queue_timeout=12；provider.py:35-38；rag_api.py:102；resources.py:49-81）。候选：隔离 embedding/OCR 与文本模型配额或预留文本槽；对并发请求做背压/排队提示；用隔离 mock 测 N=1/2/4 的 P95/错误率；不在生产打真实付费额度。
6. **重复 lexical/ScopeAdapter/public 来源聚合**（agent.py:447/567-584；rag_service.py:365/390-415；rag_scope_adapter.py:381-419；public 178 sources 每问）。候选：按授权版本缓存 public/private 合并后的只读 library，单次 lexical 结果复用；后续 top24 仅按需读取；保持权限投影、citation 校验和 scope 边界。只读实测 lexical + 重复 lexical≈0.73s；收益未测。
7. **答案/检索缓存覆盖不足**：AnswerCache 只在 strict/_learning_stream；默认 enhanced cacheHits=0；meta 仅 4 条历史 answer-cache。候选：为默认增强路径建立检索缓存（键含 user/course、证据版本/identity、query/rewrite、检索模式；不可跨权限；命中后仍完整 evidence_current）；先测真实重复率/命中率/TTL 再决定；不得缓存未校验的生效安全边界答案。

### P2：体验/工程

8. **小涯非流式 + guide 查询 Embedding 无缓存**：评估小涯 SSE/分块（保持接口兼容）、GuideKnowledge 查询向量按 identity/query 缓存、guide 冷/热加载测量；小涯无生产 timing，先隔离测。
9. **前端 reveal 感知延迟**：用本地 SSE 回放+浏览器 trace 测 click→TTFB→首 content→首可见 DOM→done；调 20fps reveal 参数；不改变答案内容。
10. **可观测性与可靠性**：补请求级阶段 span（sources/lexical/vector/embed/exact/compress/re-read/evidence_current/chunk 数）、API 队列等待 span、前端 click/首屏时间；确认 22:27 80.7s 与 12:30 51.98s unknown 原因及超时行为。

### 待测（现有证据不能决定）

- Embedding 4～9s 的 DNS/TLS/建连/网络 RTT/服务端处理/限流占比；51.98s 异常原因。
- 生产本地净 7～9s 与只读基准 3.3s 的 4～6s 差额分布。
- 22:27 中断前 80.7s 模型流内部状态；每 chunk evidence_current 实际调用数与成本；22:05/22:06 的 22/31s 差异中上游负载/RTT/输出长度占比。
- AnswerCache 在各模式真实命中率/节省；小涯真实 P50/P95 与首次可见时间；浏览器真实渲染滞后；上游 prompt caching 是否生效。

## 10. 后续安全测量方案（未执行）

1. **授权预算内的外部 API 探针**：经用户明确同意后，对 Qwen embedding/文本端点各少量（如 5～10 次）请求记录 httpx trace（DNS/connect/TLS/write/TTFB/read/total、响应 bytes、usage、request-id）；比较 query 长度/缓存 warm/cold；不重试；产出分段数字；未经同意不再发付费请求。
2. **隔离副本逐段 span**：在不改生产源码/不动数据的审计副本或只读快照中，给 RagService.sources/search 各 loop、lexical、normalize、exact、re-read、compress、evidence_current/chunk 数加 perf_counter；用 mock embedding/model transport 与确定性返回，对比生产 derived 差额；输出脱敏聚合；不写生产 DB。
3. **隔离并发实验**：mock 上游模拟 4～10s 延迟，N=1/2/4；测 api 槽/queue timeout/API_BUSY 与事件循环 lag；验证配额隔离、排队提示方案，不消耗真实 API。
4. **Chunk/SSE 与 stale 证据测试**：隔离 mock 流中统计 content chunk 数、每 chunk evidence_current 耗时；在流中改资料版本验证简化复核后仍返回 STALE_EVIDENCE；确认 final 复核和引用完整。
5. **浏览器端到端**：用现有本地 SSE fixture/本地 mock（复用既有 test-results/streaming 测试资产，不修改已有文件），测 click→fetch TTFB→首 content→首可见 DOM→done；对比 reducedMotion、reveal 参数；不调用付费 API。
6. **小涯与缓存测量**：隔离 mock 下测 GuideKnowledge 冷/热加载、guide embedding query、model generate 与 JSON 全量返回；N≥20 估 P50/P95；对默认增强路径测同问重复率与缓存假设收益（实验开关，仅隔离环境）。

## 11. 验收清单（阶段十）

- [x] 确认当前 Git/工作区基线，未改用户文件（仅新增 performance-audit/）
- [x] 主助手与小涯分别还原流程；差异表；Mermaid
- [x] 确认最近性能对应入口（DB 时间/问题吻合到 /api/agent/stream augmented-rag；缺原始请求 ID/前端时间，已披露）
- [x] 每项耗时有来源与证据等级；未确认项已标注
- [x] Embedding、SQLite/检索、文档同步/内存复用、模型/Token、缓存、SSE/前端体验专项完成
- [x] 优化建议关联代码证据；未测量项给出后续方法
- [x] 未调用真实外部 Embedding/模型/OCR/搜索；未修改源码/配置/数据库/数据；未重启生产；未 commit/push/deploy
- [x] 最终报告已生成 performance-audit/学涯AI问答完整性能审计报告.md

## 12. 证据文件（本次新增，供复核）

- 报告：performance-audit/学涯AI问答完整性能审计报告.md
- 匿名运行/账本数据：performance-audit/data/performance-data.json（仅问题标签/hash，无原文/密钥）
- 只读基准：performance-audit/data/local-readonly-benchmark.json、local-readonly-followon.json
- 审计脚本：performance-audit/scripts/ 下 audit_config.py、audit_runs.py、audit_local_readonly.py、audit_local_followon.py、audit_sqlite_plan.py、audit_scope.py、audit_db_overview.py、show_timeline.py、show_recent.py 等（均为只读；仅写新审计输出）
- 约束核对：除新建 performance-audit 文件外，未写生产 DB、未重建向量、未调用外部 API、未重启、未执行 Git 写操作；生产 health 仍正常。
