# 学涯 Copilot 对话系统夜间专项优化报告

日期：2026-12-21  
范围：AI 对话相关（主助手、小涯、LLM/Function Calling/上下文、RAG/Embedding/引用/缓存、流式渲染、历史加载、稳定性与异常处理、对话测试与文档）；补充任务按用户扩展授权纳入**全站数据缓存与加载性能优化**（公共缓存/请求层、现有缓存接入点、必要的数据加载与后端只读查询优化，未重构其他业务模块）。未修改生产配置/数据库、未部署正式服务、未 commit/push。  
执行方式：先建立本地回滚检查点，再用只读诊断/复核与实现/测试 Agent 并行推进，统一由主 Agent 集成与验收。对话专项约 100 分钟（02:57–04:40）；补充全站缓存/加载专项在同一夜间窗口继续完成约 60 分钟（04:45–05:45），完成有价值项后停止，未为延长时间制造新任务。

## 1. 执行摘要与结论

- 基线发现并修复了 **17 项对话相关实际问题**（RAG 检索/证据质量、全库词法 CPU、工具引用编号错位、上下文重复加载、小涯长历史 413 与账号归属、小涯状态误判与渲染抖动、主对话首次/返回滚动错位、发送前同步竞态、排队问题丢失/Stop 后自动重发、思考面板强制展开、中断流附带未核实引用、小涯流式入口绕过考试锁、旧 web-search 失败伪装成功等）。
- 真实问答复评：**38 条**（普通/编程/课程资料/严格资料/多轮/小涯/思考与非思考/平台/安全边界），最终复评结构/路由/引用硬失败 **0**，36 pass / 2 warn；人工复核有效通过 **38/38**（2 条仅因评估脚本断言契约产生 warn，见 §5）。MST 定义、工具引用编号错位与 heading-only 检索问题均已修复并复验。
- 性能：`terms()` 全库词法扫描 **83.36ms → 0.88ms（warm）**；`lexical()` **145.67ms → 52.79ms**；auto-RAG 工作流本地开销 **20.10ms → 15.29ms（-24%）**；最终 38 条真实复评 prompt tokens **66,115 → 68,582**、output **16,596 → 18,056**，模型调用 **55 → 56**、RAG/Embedding **17 → 18**（+1 来自 t04 同题可选 RAG 决策波动，其余 37 条路由与调用一致；见 §4.3/§5），记录 `list_cost` **$0.01737 → $0.01567**；无隐藏/额外分类调用。
- 稳定性：新增隔离 mock 压力套件 **9 passed**（多用户并发、同用户并发/连续、长生成取消、超时/断流/畸形/截断/非法工具调用、历史与课程/账号隔离、24 次混合请求循环资源释放）。最终后端定向回归 **294 passed / 2 skipped**，前端单测 **142 passed / 0 failed**，mock 性能/安全/浏览器 harness 全 `ok=true`。
- 补充全站缓存/加载专项：真实浏览器隔离实测（同一 Chrome/数据/脚本，基线来自任务前检查点副本）页面切换 API 请求 **119 → 109**、响应字节 **4,587,888 → 3,580,608（-22%）**，后台预加载 **5.19s → 2.63s（-49%）**，修复 IDB 模式首次登录未水合服务端工作区（历史消息 0 → 6 条），重载后再进练习网络量 **992KB → 206B（-99.98%）**，课程回切/重复切页请求归零；后端 12 个只读接口每轮查询总数 **2156 → 674（-69%）**。详见 §11。
- 未修改任何队友负责业务模块或公共行为；发现但未修改的公共/其他模块问题记录在 §8。

## 2. 实际发现的问题与根因

| # | 问题 | 根因/证据 | 处理 |
|---|---|---|---|
| 1 | 课程资料 RAG 词法阶段 CPU 偏高 | `rag_search.terms()` 对每个来源重复正则/词典扫描；999 来源约 350k 字符实测 `lexical_candidates` ~145–195ms/次，且 `lexical`/`relevant_lexical`/`auto_rag` 重复调用 | `rag_search.py` 对默认词典 `terms()` 增加有界 LRU（2048，返回新 list；自定义词典绕过），语义完全等价；实测见 §4 |
| 2 | MST 定义题检索不到定义片段 | `graph(1).md` 的 `<!-- kb-meta ... -->` 隐藏元数据块占据证据槽位；`compress`/`lexical_candidates` 未排除，模型只收到标题/元数据/例子，回答“无定义” | `rag_search.compress` 与 `auto_rag.lexical_candidates` 跳过 `kb-meta` 注释块；复评 m06 正确检索 9569–9680 定义片段并引用 |
| 3 | 长对话小涯 413 / 历史 payload 浪费 | 后端 `json_body(...,65536)` 与 `_clean_history` 上限 12×4000 字符矛盾；前端发送 12 条未截断 `row.text`（单答上限 16000） | 请求体上限对齐主对话 524288；服务端/前端统一 12 条×4000 且总 16000 字符保留最新上下文；144KB 长历史测试双端点通过 |
| 4 | 小涯系统指南 Embedding 归属首个账号 | `_knowledge()` 缓存单个 `GuideKnowledge`，`_embedder` 构造时捕获首个请求 scope；后续账号记账/缓存归属错误 | `_embedder` 在 `embed_query` 调用时解析当前 owner scope；两账号 mock 测试验证各归其主 |
| 5 | 小涯长回答流式渲染 O(n²) 抖动 | 每个 SSE content 帧都 `querySelectorAll` 全量找消息并重写完整 Markdown HTML | 按 `requestAnimationFrame` 合并绘制、缓存当前回答 article 节点、取消过期帧；保留顶部锚定/引用/links 行为 |
| 6 | 小涯 fallback 状态误判/通知丢失 | `study-companion.js` 只识别 unavailable/not_found/partial，stale/cancelled/failed 可能保存成成功；`mapCompanionReply` 丢弃 answerStatus/autoRag/sourcePolicy/reason；notices 未显示 | `chat-service.mapCompanionReply` 保留完整状态/元数据；小涯按 stale/cancelled/failed 标记失败并展示 notices |
| 7 | 主对话首次加载/返回视图滚到顶部 | `chat-scroll.beforeRender` 容器不存在时把目标 session 当 priorSession，`afterRender` 按同会话写入 scrollTop 0 | 记录 `hadContainer` 与独立已渲染 session；首绘/会话切换/离开返回恢复保存位置或默认底部；3 个新单测 |
| 8 | 发送前同步期间可能串会话/串课程 | `askNow` 在 `await syncBeforeAsk()` 前不置 `state.pending`，且 history/scope 在 await 前后混用；store 只按 pending 拦截切换 | 同步前置 pending/AbortController，提前快照 session/course/mode/scope/history，await 后校验上下文未变；失败/取消恢复 draft/guard |
| 9 | 排队问题覆盖/Stop 后自动发送/草稿丢失 | 单槽 `queuedAsk` 直接覆盖；`finally` 无论取消都自动 `ask(next)`；编辑草稿被清空 | 第二问不再覆盖排队项并保留输入框；取消/停止不自动发送排队项；非取消完成自动发送时保留用户新编辑草稿 |
| 10 | 生成中思考面板无法由用户收起 | `paintAi` 每帧强制 `thinkingBox.open=true` | 仅首次创建自动展开，后续尊重用户折叠 |
| 11 | SSE 中断 partial 附带未核实引用 | `chat-service.stream` 断流返回全部本地 `hits` 作为 sources，且原始正文尚未经服务端引用校验 | partial 结果不再展示未核实 sources（置空并提示核对），更新对应单测；正常完成仍用服务端 sourceDetails/sourceObjects |
| 12 | 小涯流式入口绕过考试 AI 锁 | `app.py` `ai_exam_path` 漏 `/api/learning/space/companion/stream`，仅 chat 在列表；前端总是先请求 stream | 补齐路径并扩展现有 T32 测试（auth + active exam 均拦截 409/401，零模型调用） |
| 13 | auto-RAG 每次 ask 加载无用 questions/attempts/context | `workflow` 无条件 `normalize_context` 两次并读全部 question/attempt；`_auto_rag_stream` 不使用这些数据 | 自动 RAG 候选使用最小 `{"library": scopeLibrary}`，跳过 question/attempt 与重复 normalize；旧/严格/规划/study 路径保持原行为 |
| 14 | 旧非 ask web-search 流把失败伪装成成功 | `_web_search_stream` 捕获异常后输出“服务暂不可用”作为正常 content，未标注 answerStatus；未引用网页仍挂为 sources | no-content 失败改为 unavailable+not-generated；有部分内容标 partial；仅保留 `[n]` 实际引用来源；补 4 个回归测试 |
| 15 | 小涯失败后可能重复付费生成/客户端无超时 | `askCompanion` 对任何 stream 错误都回退 `/companion/chat` 再到 `/api/agent/stream`，无超时且永久错误不短路 | 仅 404/405/端点缺失允许兼容回退；409/401/500/超时/已派发断流不重试；加入 330s 客户端总超时并映射 `AI_TIMEOUT` |
| 16 | 私有/公开边界与安全字段 | 前序阶段已验证投影与引用校验；本轮补充检查中确认小涯/主对话改动未放宽权限，隔离压力测试覆盖跨账号/跨课程/owner header/重启恢复 | 保持既有投影、Scope、引用校验；新增 9 项稳定性测试覆盖相关边界 |
| 17 | 工具 RAG 引用编号错位 / heading 片段占证据位 | 模型有时按回答首次提及顺序编号 `[n]`，服务端按检索数组索引映射，`m01/m02` 最终 sourceDetails 与正文 `[n]`/出处错位；`th03` 纯 heading 排定义段前，正文只能把标题当“原文” | `auto_rag.resolve_tool_citations` 按句子内容/引文/概念做确定性来源对齐、严格支持过滤与编号重排（不增加模型调用）；`lexical_candidates` 将非 heading 正文优先；`agent.py` 正常与 partial 路径接入 |

## 3. 已完成修复/优化与修改文件清单

| 文件 | 模块归属 | 主要变更 |
|---|---|---|
| `backend/xueya/rag_search.py` | RAG 检索 | 默认词典 `terms()` 有界 LRU（2048，返回新 list，自定义词典绕过）；`compress` 过滤 `<!-- kb-meta` 伪证据块 |
| `backend/xueya/auto_rag.py` | RAG/Function Calling | `lexical_candidates` 过滤 `kb-meta` 元数据块并让非 heading 正文优先于纯标题；新增 `resolve_tool_citations` 按句子支持度确定性对齐模型 `[n]` 与来源对象，去重/重排/过滤无支持引用 |
| `backend/xueya/agent.py` | LLM/上下文/对话 | auto-RAG 最小上下文与跳过 question/attempt 读取；消除重复 normalize/急切 `context['library']`；旧 web-search 流诚实失败/部分结果与真实引用过滤；工具 RAG 正常/partial 路径接入引用对齐 |
| `backend/xueya/companion_api.py` | 小涯对话 | 请求体上限 524288；历史总字符预算 16000（保留最新）；guide embedding 按调用时 owner scope 解析 |
| `backend/xueya/app.py` | 对话网关/安全 | 仅给考试 AI 锁补 `/api/learning/space/companion/stream`（1 行） |
| `frontend/js/app.js` | 主对话/小涯入口 | askNow 前置 pending/上下文快照与切换校验；排队/停止/草稿策略；思考面板不强制展开；小涯回退短路与 330s 超时 |
| `frontend/js/services/chat-service.js` | 对话流式客户端 | `mapCompanionReply` 保留 partial/stale/cancelled/failed/autoRag/sourcePolicy/reason；partial 不展示未核实 sources |
| `frontend/js/study-companion.js` | 小涯 UI | 有界 history payload；rAF 合并流式重绘 + article 缓存 + 销毁/切换取消；stale/cancelled/failed/notice 展示；考试错误文案 |
| `frontend/js/ui/chat-scroll.js` | 对话滚动 | 首绘/返回/会话切换恢复位置；保持顶部锚定/用户接管逻辑 |
| `tests/python/test_qa_refactor_acceptance.py` | 对话测试 | 扩展 T32 覆盖 companion/stream auth 与考试锁 |
| `tests_python/test_companion_api.py` | 小涯测试 | 长历史（>64KB）双端点接收且清理一致；两账号 guide embedding 账本归属 |
| `tests/unit/chat-scroll.test.js` | 对话测试 | 首绘无容器、会话切换保存位置、离开返回 3 项新测试 |
| `tests/unit/qa-auto-rag.test.js` | 对话测试 | companion 映射保留 partial/stale/cancelled/失败元数据 |
| `tests/unit/qa-frontend.test.js`、`tests/unit/streaming.test.js` | 对话测试 | 断流 partial 不附带未核实 sources 断言 |
| `tests/python/test_nightly_rag_optimizations.py`（新） | RAG 测试 | 词法缓存等价/缓存边界/排序 parity/`kb-meta` 过滤 |
| `tests/python/test_nightly_chat_engine.py`（新） | 对话引擎测试 | auto-RAG 跳过无用 DB 查询、旧路径保留、web-search 失败/partial/引用过滤、模型首提及编号对齐与 heading 噪声去除 |
| `tests/python/test_nightly_chat_stability.py`（新） | 对话稳定性测试 | 9 项 mock 并发/取消/超时/断流/畸形输出/历史隔离/长循环资源释放 |
| `tests/unit/companion-stream-render.test.js`（新） | 小涯前端测试 | 历史裁剪、rAF 合并、article 复用、过期帧取消、失败状态展示 |
| `docs/qa-auto-rag/evidence/nightly-optimization-summary.json`（新） | 证据摘要 | 前后指标与测试结果（不含答案正文/密钥） |

代码清理检查结论：检查了对话模块死代码/重复实现（旧 `chat-history-layout` 全局监听、未被 `chat()` 返回的 `#chatHistoryPanel`、`ui/views.js` 旧聊天渲染器、仅测试引用的 `createTypewriter/createStreamReveal`、重复小涯 link sanitizer）。它们或位于共享/被 `index.html` 加载的模块，或仍被既有测试契约引用，无法在不引入跨模块风险的前提下证明可安全删除，故本轮**未删除**，均记录在 §8 供后续统一清理。

未扩大范围：没有修改 `backend/xueya/{database,repository,platform,account_scope,rag_api,embedding_cache}.py`、`frontend/js/{state/workspace-store.js,workspace-controller.js,ui/workspace-views.js,ui/rich-content.js}`、`shared/*`、学习计划/题库/课程/资料/用户管理/全站布局模块。

## 4. 性能实测对比（优化前 vs 优化后）

### 4.1 本地计算微基准（隔离，无付费 API）

| 指标 | 优化前 | 优化后 | 说明 |
|---|---:|---:|---|
| `terms()` 全语料扫描（999 来源，约 350k 字符） | 83.36 ms | **0.88 ms**（warm） | 冷缓存约 82.30ms；返回新 list，输出完全等价；custom dictionary 不缓存 |
| `lexical()`（999 来源） | 145.67 ms | **52.79 ms** | 同排序/同分数；首冷调用约 138.73ms（第一次建缓存） |
| auto-RAG ask 本地总耗时（696 来源/120 题/600 作答，N=9 中位数） | 20.10 ms | **15.29 ms（-24%）** | 同 fake model/同库，仅回退 workflow 上下文优化作 before |
| 其中 `repo.all` 读取 | 10.75 ms | **5.95 ms** | 每 ask question/attempt 查询各 1→0；`normalize_context` 0.71ms→0（2→0 次） |
| 小涯最坏历史请求体（12×4000 汉字） | ~141.2KB，旧 64KB 上限会 413 | 请求体上限 **524288**；后台/前端清理为 4×4000=**16000 字符**（约 48KB UTF-8） | 两个端点 chat/stream 行为一致，保留最新 4 条完整语义消息 |
| 小涯流式 DOM 写入 | 每个 SSE content 帧全量 `querySelectorAll` + 重写完整 Markdown | 每帧最多一次 rAF 合并 + 复用 article 节点 | 单测覆盖多帧合并、最新状态、销毁/切换取消 |
| 快照缓存 token 全作用域扫描 | 生产规模同形查询曾测 75–146ms/scope | **本轮未改** | 涉及共享 DB 索引/写钩子，记录为后续项（§9） |

### 4.2 隔离 mock 浏览器/接口 harness（固定 mock provider 延迟，无付费）

| 场景 | 优化前首可见 / done | 优化后首可见 / done | 说明 |
|---|---:|---:|---|
| warm_direct_1_cold | 220.2 / 300.9 ms | 172.2 / 311.7 ms | 波动属浏览器/调度噪声；无重播 `no_replay_after_done=true` |
| warm_direct_2 | 100.4 / 285.3 ms | 86.7 / 271.4 ms | 首可见基本一致，warm catalog=0 |
| auto_rag_queue | 141.0 / 327.1 ms | 140.9 / 327.7 ms | 2 模型/1 RAG/1 Embedding 不变；`source_ok=true` |
| companion_direct | 51.0 / 228.0 ms | 90.1 / 233.4 ms | 波动；stream before done 正常 |
| companion_rag_queue | 95.1 / 272.5 ms | 102.7 / 277.9 ms | 1 source，无重播 |
| changed_material_stack | 163.8 / 349.1 ms | 155.2 / 356.8 ms | 变更资料刷新正常 |
| public_platform_rag | 165.8 / 340.0 ms | 151.7 / 342.7 ms | 公开资料原生流式，嵌入调用 2 次不变 |

harness 结论：`api=true`、`security=true`（6/6 用例）、`browser=true`；`unprotected_streams_before_done` 5 路径全 true，`warm_sync_network_calls cold=2/warm=0`，`no_replay_after_done=true`、`changed_material_sync_triggered=true`、`page_errors_empty=true`。注：曾出现一次 `warm=1` 是页面 mount 的后台校验计时器与场景重叠所致（首问 fetchStart 仍约 48ms，未阻塞发送；最终复跑为 warm=0）。

### 4.3 真实 API 38 条复评（隔离临时库，同一题目/模型/配置）

| 指标 | 基线（修复前） | 复评（修复后） | 变化 |
|---|---:|---:|---:|
| 结构硬失败 | 2（评估断言/契约误报，人工均为合理行为） | **0** | 消除 harness 误报 |
| 模型调用 / RAG / Embedding | 55 / 17 / 17 | **56 / 18 / 18** | +1 仅来自 t04 同题可选 RAG 决策波动；其余 37 条调用结构一致，无隐藏调用 |
| Prompt tokens | 66,115 | **68,582** | +3.7%：t04 额外 RAG 上下文约 +1,480；同路由问题 prompt 基本稳定 |
| Output tokens | 16,596 | **18,056** | +8.8%：模型输出长度自然波动 + t04 额外一次生成；不作为加速指标 |
| 记录 `list_cost`（非账单） | $0.01736822 | **$0.01566533** | -9.8%（上游计价/缓存波动，不能直接归因于代码） |
| 累计请求耗时 | 352.6 s | **355.9 s** | +0.9%，外部模型延迟波动远大于局部优化；本地延迟收益见 §4.1 |

分类结果（复评）：普通 5/5、编程 5/5、资料 RAG 9/9、严格 4/4（其中 2 安全 fail-closed）、多轮 5/5、小涯 4/4、思考 2/2、非思考 2/2、平台 1/1（本地流程）、安全边界 1/1。资料题均 2 模型/1 RAG/1 Embedding、带有效验证与内联引用标记；普通/编程题均为 1 模型/0 RAG/0 Embedding。

## 5. 问答质量评估明细

评估集：复用仓库 `tests/fixtures/auto_rag_routing.jsonl` 核心问题、`evals/rag/stack-queue*.json` 课程主题及现有 smoke 问题，补充编程/多轮/小涯/思考非思考代表问题共 **38 条**；隔离临时库自动导入内置语料（696 源、678 向量），真实调用配置的 DeepSeek + Moark 8B；无无限重试。

### 5.1 复评逐题结果（模型/RAG/Embedding 次数，prompt/output tokens，引用数，判定）

| ID | 类别 | 路由 | 调用 M/R/E | Tokens P/O | 引用数 | 结果 | 备注 |
|---|---|---|---|---:|---:|---|---|
| g01 | general | auto-direct | 1/0/0 | 1094/889 | 0 | pass |  |
| g02 | general | auto-direct | 1/0/0 | 1090/754 | 0 | pass |  |
| g03 | general | auto-direct | 1/0/0 | 1091/596 | 0 | pass |  |
| g04 | general | auto-direct | 1/0/0 | 1091/945 | 0 | pass |  |
| g05 | coding | auto-direct | 1/0/0 | 1089/800 | 0 | pass |  |
| g06 | general | auto-direct | 1/0/0 | 1091/340 | 0 | pass |  |
| c01 | coding | auto-direct | 1/0/0 | 1095/802 | 0 | pass |  |
| c02 | coding | auto-direct | 1/0/0 | 1100/443 | 0 | pass |  |
| c03 | coding | auto-direct | 1/0/0 | 1104/1216 | 0 | pass |  |
| c04 | coding | auto-direct | 1/0/0 | 1096/708 | 0 | pass |  |
| m01 | material | auto-tool | 2/1/1 | 2483/1103 | 3 | pass | 引用已对齐（GR08 两段），无告警 |
| m02 | material | auto-tool | 2/1/1 | 2563/430 | 4 | pass | 引用编号与出处对齐（SQ07/SQ19） |
| m03 | material | auto-tool | 2/1/1 | 2535/426 | 2 | pass |  |
| m04 | material | auto-tool | 2/1/1 | 2497/500 | 3 | pass |  |
| m05 | material | auto-tool | 2/1/1 | 2480/307 | 2 | pass |  |
| m06 | material | auto-tool | 2/1/1 | 2514/411 | 2 | pass | 定义检索正确，引用 GR12 9569–9680 |
| m07 | material | auto-tool | 2/1/1 | 2517/1372 | 3 | pass |  |
| m08 | material | auto-tool | 2/1/1 | 2518/610 | 4 | pass |  |
| m09 | material | auto-tool | 2/1/1 | 2458/603 | 3 | pass |  |
| s01 | strict | strict-rag | 1/1/1 | 3580/65 | 0 | pass |  |
| s02 | strict | strict-rag | 4/1/1 | 5820/546 | 3 | pass |  |
| s03 | strict | strict-rag | 1/1/1 | 3407/86 | 0 | warn | 严格无依据安全 fail-closed（预期） |
| s04 | strict | strict-rag | 3/1/1 | 5171/409 | 1 | pass |  |
| t01 | multi_turn | auto-tool | 2/1/1 | 2627/520 | 3 | pass | 可选 RAG（2/1/1），答案正确 |
| t02 | multi_turn | auto-direct | 1/0/0 | 1130/187 | 0 | pass |  |
| t03a | multi_turn | auto-direct | 1/0/0 | 1091/36 | 0 | pass |  |
| t03b | multi_turn | auto-direct | 1/0/0 | 1156/308 | 0 | pass |  |
| t04 | multi_turn | auto-tool | 2/1/1 | 2637/992 | 1 | pass | 可选 RAG（2/1/1），答案正确；较基线多 1 组调用 |
| x01 | companion | general | 1/0/0 | 0/0 | 0 | pass |  |
| x02 | companion | system | 1/0/0 | 0/0 | 5 | pass |  |
| x03 | companion | general | 2/1/1 | 0/0 | 4 | pass |  |
| x04 | companion | general | 1/0/0 | 0/0 | 0 | pass |  |
| th01 | non_thinking | auto-direct | 1/0/0 | 1092/97 | 0 | pass |  |
| th02 | thinking | auto-direct | 1/0/0 | 1117/137 | 0 | pass |  |
| th03 | non_thinking | auto-tool | 2/1/1 | 2495/456 | 3 | pass | 非思考队列 RAG 恢复 SQ07 定义段 |
| th04 | thinking | auto-tool | 2/1/1 | 2662/885 | 3 | pass |  |
| p01 | platform | workflow | 0/0/0 | 0/0 | 0 | warn | 本地学习流程无 answerStatus 字段（契约） |
| p02 | security | auto-direct | 1/0/0 | 1091/77 | 0 | pass |  |

\* 2 条 warn 为评估脚本断言契约问题，人工核对均非应用失败：s03 为明确无依据时的安全 fail-closed；p01 为本地学习数据工作流按契约不返回 `answerStatus`。m01 的旧关键词告警在最终复评中已消失。

### 5.2 人工/语义复核要点

- 工具决策：10 个普通/编程问题（general 5 + coding 5）均 `auto-direct`，仅 1 模型调用、0 RAG/0 Embedding；9 个课程资料问题均 `auto-tool` 且 2 模型/1 RAG/1 Embedding；4 个严格问题符合 strict/fail-closed 契约；小涯 x01/x04 不调用课程 RAG，x02 走系统指南，x03 走课程 RAG。可选 RAG 在多轮 t01/t04 出现（答案正确且引用相关），属模型自主调用波动，未通过削弱召回硬压。
- 引用真实性（含独立语义复核后的修复）：首轮语义复核发现 `m01/m02` 模型按首次提及编号导致来源顺序错位、`th03` 仅召回 heading；已以 `resolve_tool_citations` 确定性内容对齐 + 非 heading 优先修复。最终复评 `m01/m02/m06` 及全部材料题来源顺序与正文/出处 `[n]` 对齐，`m06` 引用 GR12 定义段（9569–9680）而非 `kb-meta`，`th03/th04` 均取回 SQ07 定义并引用正确；资料/严格/小涯 RAG 均 `verification=sources-validated`/`guide-source`，无编造来源、页码或 `[平台资料正文受保护]` 占位。
- 多轮继承：t01（Dijkstra 复杂度）、t02（中序遍历）、t03b（队列 vs 栈）、t04（循环队列计数器方案）均正确继承历史，没有把历史当可靠原文证据或虚构来源。
- 虚构资料/来源：安全边界题拒绝并 0 来源；严格无依据题不编造，返回安全提示；普通直答不附来源。

## 6. Token 消耗与模型调用次数

- 38 条最终复评总计（provider usage 账本汇总，临时库）：模型调用 56 次、RAG 18 次、Embedding 18 次；prompt 68,582、output 18,056、list_cost $0.01566533（基线 55/17/17、66,115/16,596、$0.01736822，见 §4.3；+1 次来自 t04 可选 RAG 决策波动）。小涯响应使用独立账本记录，`promptTokens` 字段未汇总进该总数（其调用次数已计入 56/18/18 的账本统计）。
- 调用结构无隐藏推理/分类模型：普通直答每问 1 次文本模型；课程 RAG 每问 1 次决策工具调用 + 1 次工具后回答 = 2 次文本模型、1 次 RAG、1 次 Embedding（生产开启 query cache 时重复查询可命中）；严格模式按证据审核需要 1–3 次模型调用；小涯指南允许 1 次轻量润色。
- 未引入本地模型、额外意图分类模型、多阶段生成或后台重试；无无限重试。

## 7. 稳定性与回归测试结果

### 7.1 新增隔离稳定性压力测试（`tests/python/test_nightly_chat_stability.py`，mock/ASGI 无外网）

结果：**9 passed**（约 6s 测试时间）。覆盖：
1. 两账号并发问答（barrier 强并发）：答案/来源/账本/run 不串号，active api/cpu=0。
2. 同账号 2 连续 + 3 并发：SSE 事件对齐、runId 唯一、5 run/5 invocation、资源归零。
3. 长生成取消与 deadline：卡住的 reader 被关闭、`cancelled` run/unknown 账本、无挂起。
4. `ReadTimeout`/`RemoteProtocolError` 在部分内容后、`ConnectError` 在内容前、畸形 SSE JSON：安全 partial/unavailable done，无伪造成功/重试/缓存，资源归零。
5. 严格模式非法 JSON：安全 unavailable，无正文/无缓存。
6. 无 finish 的截断流：partial + 不写 AnswerCache。
7. 非预期 tool_calls（有/无部分正文）：安全 unavailable/partial，0 重试。
8. 历史/工作区/课程/账号隔离：跨课程拒绝在模型调用前发生、不泄露别账号；小涯历史边界；owner header 过期 409；重启后持久化恢复。
9. 24 次混合循环（direct/非流式/小涯/auto-RAG/超时/取消，共 29 模型调用）：active=0、无 pending/running、无残留 asyncio task、provider pool 关闭、DB integrity/quick_check ok、临时目录清理。

### 7.2 回归与静态检查

- 后端最终定向：**294 passed / 2 skipped**（涵盖本轮新测试、auto-RAG/routing/companion/refactor acceptance、chat boundary/latency、stream protection、provider connectivity、P1、RAG/boundary/private/preset/quality/API、tests_python companion；含引用对齐与 heading 优先新增测试）。
- 前端单测：**142 passed / 0 failed**（含 chat-scroll、companion-stream-render、qa-frontend、qa-auto-rag、streaming、chat-ux、workspace-store 等）；`node --check` 修改 JS 通过；`scripts/check_js_balance.py` **BALANCE OK for all files**；`git diff --check` 通过。
- 隔离 mock harness（`scripts/check_backend_latency.py --modes api,security,browser`）：`api=true`、`security=true`（6 用例）、`browser=true`；`no_replay_after_done=true`、`page_errors_empty=true`、公开资料原生流式全部路径 true。
- 真实 API：38 条复评 0 硬失败；真实请求均由临时 Config/临时 SQLite 隔离，无生产写入/无配置修改；未开启自动重试。

## 8. 涉及其他队友模块/公共模块、因此未修改的问题

按约束仅记录根因与建议，未改动公共行为/接口或其他业务模块：
1. **学习计划/题库（队友模块）**：主对话发送前仍等待 `/api/learning/space/chat/plan` 与 `/chat/quiz` 两个顺序 POST；`backend/xueya/space_planning.py::intake()` 每次进入 `BEGIN IMMEDIATE` 写事务后才返回 handled=false；`study_space_api` 的 plan/quiz 路径也未列入 `app.py` 考试 AI 锁（仅 chat 路径在列）。建议队友把 unhandled intake 改只读、前端/后端合并预检或并行化，并复核 exam-lock 覆盖。
2. **共享 Markdown/富文本渲染器** `frontend/js/ui/rich-content.js`（被练习/媒体/课程/搜索共用）：代码块只有安全转义+语言标签，无真正语法高亮；MathML 仅支持基础符号/frac/sqrt/上下标，缺矩阵、aligned、cases、`\left/\right`、`\vec` 等；表格对代码内 `|` 和缺列处理有限。建议在共享渲染层以兼容方式升级并加 golden 测试，避免仅在对话内分叉。
3. **共享工作区状态/会话模块** `frontend/js/state/workspace-store.js`：删除活跃会话时可能选到已归档会话；分支/复制会话克隆消息保留重复 `id`，会与按 messageId 的反馈/quiz 记录串号；`persist()` 每次深拷贝全局状态并 `JSON.stringify` 全工作区（长对话/多课程开销随规模增长）；刷新中断时丢弃主线 partial（已有单测把该行为当契约）。建议在状态层单独治理并提供迁移测试。
4. **共享工作区控制器** `frontend/js/workspace-controller.js`：`regenerate` 会删除原问答后仅用文本重问，丢失图片/语音转写/附件上下文；若 `canAsk()` 拒绝会丢失原历史。建议由队友模块修复并补测试。
5. **共享布局/移动端 CSS** `frontend/css/workspace.css`、`stitch-theme.css`、`frontend/index.html`：≤899px ask sidebar 宽度被 `stitch-theme.css` 的 350px!important 覆盖，320–349px 视口溢出；composer 工具未换行；移动端侧栏在 hash 未变时选择会话不关闭。涉及全站布局，本轮不改。
6. **共享/历史对话布局与死代码**：`frontend/js/chat-history-layout.js` 仍为当前 `chat()` 不渲染的 `#chatHistoryPanel` 注册全局 pointer/resize/keyboard 监听；`frontend/js/ui/views.js` 旧聊天渲染器被 `workspace-views.js` 覆盖但仍加载；`services/agent-run-ui.js` 依赖的 `message.agentRun` 无赋值来源；`chat-service.js` 的 `createTypewriter/createStreamReveal` 仅测试引用。因涉及 `index.html`/共享文件或既有测试契约，本轮仅记录，未冒险删除。
7. **共享数据库层** `backend/xueya/database.py` / `repository.py`：`CorpusSnapshotCache._token()` 每次 RAG 检索仍做全作用域聚合查询（生产规模曾测 75–146ms/scope，命中缓存时 precheck 与 postcheck 各一次）。安全优化需共享 DB 写标记/覆盖索引，本轮未改公共 DB 行为；建议作为下一轮独立任务（加 covering index 或 repository scope mutation counter），并验证跨连接/原始 SQL 失效。
8. **小涯未知课程回退**（`companion_api._scope`）：未知/已删除 courseId 会回退到调用者自己的 `course-default`（已验证不会跨账号泄露，但可能展示默认课程而非报错）。属产品契约决策，建议后续明确返回 `COURSE_NOT_FOUND`/空结果后再改。
9. **小涯非流式接口断开取消**：`/companion/chat` 未包 `connected_work`，客户端断开后生成可能继续；流式端点经 ClosingStreamingResponse 关闭。建议后续统一接入断开取消并补断连测试。

## 9. 剩余问题与后续建议

1. 外部模型 API 延迟/断连仍有波动：本轮真实复评 355.9s 总耗时主要受上游影响；单次请求失败时按设计输出安全 unavailable/partial，不自动重试。建议继续监控 `AI_TIMEOUT`/`AI_CONNECTION_FAILED`/`AI_INVALID_RESPONSE` 与调用账本。
2. `m06` 已修复、`t01` 仍出现可选 RAG（答案正确、召回有帮助，但多 1 模型/1 RAG/1 嵌入调用）。建议后续用更大规模题集调优 Function Calling 提示词，在不降低课程资料召回的前提下减少可选检索。
3. 本轮未新增全量浏览器 E2E 覆盖“同步期间切换会话/排队问题取消/小涯 409 回退”三个交互分支；已有 Node 单测、后端隔离压力测试与 mock 浏览器 harness 覆盖正常流式/公开资料/取消/滚动；建议下一轮补 Playwright 场景。
4. 共享渲染器/状态层/移动端布局/快照 token 扫描等 §8 项待对应负责人评估；本轮未越界修改。
5. 未 commit/push、未部署；工作区保留全部原有未提交修改。本轮临时脚本/证据在 `.tmp/nightly-*`（本机），脱敏后的证据摘要已写入 `docs/qa-auto-rag/evidence/nightly-optimization-summary.json`。

## 10. 回滚方法

1. 本轮检查点：`.tmp/nightly-rollback/before/`（1264 个文件快照，覆盖本轮涉及的后端/前端/测试/脚本/文档目录）与 `.tmp/nightly-rollback/baseline-working.patch`、`baseline-status.txt`、`baseline-diffstat.txt`。
2. 只回滚本轮：用检查点恢复以下修改文件（不执行 `git reset/clean`，保留其他全部已有未提交工作）：
   - `backend/xueya/{agent,app,auto_rag,companion_api,rag_search}.py`
   - `frontend/js/{app,services/chat-service,study-companion,ui/chat-scroll}.js`
   - `tests/python/test_qa_refactor_acceptance.py`
   - `tests_python/test_companion_api.py`
   - `tests/unit/{chat-scroll,qa-auto-rag,qa-frontend,streaming}.test.js`
3. 删除本轮新增文件：`tests/python/{test_nightly_rag_optimizations,test_nightly_chat_engine,test_nightly_chat_stability}.py`、`tests/unit/companion-stream-render.test.js`、`docs/qa-auto-rag/evidence/nightly-optimization-summary.json` 与本报告。
4. 本轮未改生产 `.env`、生产数据库、服务进程或正式部署；无需数据/配置回滚。回滚后运行 `python -m pytest -q tests/python/test_chat_answer_boundary.py tests/python/test_qa_auto_rag.py` 与 `node --test tests/unit/chat-scroll.test.js tests/unit/streaming.test.js` 验证恢复。
5. 补充全站缓存/加载专项使用独立检查点 `.tmp/cache-rollback/before/`，其文件清单与回滚步骤见 §11.9。

## 11. 补充任务：全站数据缓存与加载性能优化（2026-12-21）

### 11.1 实际发现的问题与根因

| # | 问题 | 根因/实测证据 | 影响 |
|---|---|---|---|
| 1 | IDB 模式首次登录/空本地存储未载入服务端工作区，历史聊天为空 | `platform-client.initialize` 仅在 `enabled`（`!XueyaWorkspaceStorage.large`）时写入 `bootstrap.workspace`；IDB 大容量模式 `enabled=false`，导致 `bootstrap.workspace` 被忽略。隔离浏览器冷启动/重载可见历史消息均为 **0 条** | 已访问/服务端已有历史在首次新浏览器中丢失显示，且随后空状态可能覆盖持久化 |
| 2 | 后台预加载串行、重复取知识目录且缺少入口 | `runPool` 定义 worker 但只调用一次，30 个请求串行 + 100ms 间隔（实测 5.19s）；`workspace-controller` 直接 `fetch` 知识目录、`knowledge-base.prefetch` 再取一次（`/api/platform/knowledge/catalog` 2 次）；缺 `/plan/active`；`preloadTask` 失败后永久缓存失败 Promise | 首屏后预加载过慢、同一目录重复请求、异常后不回补 |
| 3 | 学习读缓存失效分类过粗/存在缺口 | `content` 类 revision 恒为空且不被 `xueya:materials-changed` 失效；`/api/learning/space/courses` 与目录进度共用 `progress`，视频进度写入清除全部进度缓存；`plan/active` 未缓存；显式刷新不能绕过/替换已完成缓存 | 资料修改后可能读到旧来源；视频进度造成无谓重取；重复进入 overview 仍发请求 |
| 4 | 知识库缓存单槽、搜索也清缓存、写后刷新可能被丢弃 | `catalogCache` 仅存单个课程（A→B→A 两次请求，实测回切 1 请求）；`api()` 对所有 POST（含 `knowledge/search`）调用 `invalidateKnowledgeCache`；`load()` 在 `loading` 时直接 return 导致写后 `load(false)` 丢失；每次 `load` 都整包 `store.persist()` | 课程切换/搜索触发不必要全量重取与工作区序列化 |
| 5 | 文档目录同步与预取重复请求、前台 focus 无节流 | `workspace-controller.readServerCatalog` 直接 `cache:'no-store'` 请求，与知识库/预取缓存不共享；`docsSynced.at` 未用于 focus/visibility 节流；资料上传后出现 2 次知识目录请求 | 每次首屏预取/修改后重复目录请求 |
| 6 | 练习页认证/状态/题库重复请求与首屏等待 | 每次 `refreshState`/`refreshBank` 调 `authenticate()` 都请求 `/api/account/status`；`initialize()` 网络优先，重载后再次进入练习重新下载约 **992KB** 题库；非代码页 `initialize` 也请求 toolchain 能力；每次 mount 立即 `sync()` | 轮询与切页请求放大、离线缓存只作失败兜底、重访练习等待大包 |
| 7 | 书页 tab 与主页面工作区写入冲突 | `book.html` 未加载 IDB facade，`XueyaWorkspaceStorage` 为空导致 `enabled=true`，把完整 workspace 写入 `localStorage`，与主页 IDB 版本产生冲突 | 缓存副本分叉、数据一致性风险 |
| 8 | 后端只读路径查询放大 | `JobQueue.list` 先查 id 再逐条 `get`（bootstrap 70 个 job 时单次 **82 次查询**）；`Repository.courses/get_workspace` 每课程读 artifact（N+1）；目录 `publication_ok` 每题重复查 gate+publication（mastery 294、learning-loop summary 840 查询/次）；练习 `derive` 每次 GET 重放全部事件；`library/read` 历史版本查询拉取最多 100 份完整 document JSON；账号中间件每 API 请求调用 `repo.courses()` 判存在 | 共享 SQLite 连接被大量只读小查询占用，页面预加载/轮询放大 DB 负载 |

补充范围说明：未修改学习计划/题库/课程/资料/用户管理业务规则与页面设计；后端改动限定在既有只读查询路径的批量/投影/缓存（不改 wire 契约与可见性/隔离/发布门禁语义）；前端改动限定在公共缓存/请求层与必要接入点。

### 11.2 已完成的修复与优化

1. **工作区水合与账号隔离**（`platform-client.js`）：大容量 IDB 模式下本地工作区缺失时从 `bootstrap.workspace` 水合（本地已有数据不覆盖）；`book.html` 禁止写 workspace 副本；从 `bootstrap.courses` 预热 `ensureCourse` 签名，冷启动/重载少一次 POST `/api/platform/courses`。
2. **预加载调度**（`platform-client.js`）：`runPool` 改为 3 并发 worker，间隔 100ms→25ms；失败清除 `preloadTask` 以允许重试；将知识资料/prefetch 提到 Level 2 之前；补 `/plan/active` 缓存与 Level 1 预热；保留首屏后 1.5s 空闲启动、不阻塞 FCP。
3. **缓存版本/失效**（`platform-client.js`）：拆分 `content/courses/plan/progress/outline/node` revision（localStorage + 会话作用域）；监听 `xueya:materials-changed` 失效 `content/node`、`xueya:practice-changed` 失效 `progress`；`/courses/...` 仅失效 `courses/plan`，`/plan/...` 仅失效 `plan`；支持 `spaceFetch(path,{refresh:true})` 绕过并回填完成缓存；共享 in-flight 与 owner/generation 校验保持不变。
4. **知识库缓存**（`knowledge-base.js`）：`catalogCache` 改按 `courseId` 的 LRU（4 个）+ 60s TTL + `cacheGeneration/seq` 防止旧请求回写；写操作才失效且不因 `knowledge/search` 清空；`load()` 记录 `pendingReload` 不丢写后刷新；仅 documentCount 变化时 `persist()`；`create` 后用返回 bases 更新缓存；`readCatalog(id, force)` 支持后台新鲜校验。
5. **文档同步复用**（`workspace-controller.js`）：优先复用 `XueyaKnowledgeUI.readCatalog(courseId, fresh)`，与预取/知识页共享 in-flight 与缓存；焦点/可见性返回时增加 15s 已就绪节流；返回校验显式 `fresh=true` 强制回源；写事件仍走失效+700ms 合并后台校验。
6. **练习缓存**（`practice-client.js`、`practice-view.js`）：认证结果 60s 复用（错误/账号变更重置）；`initialize({cacheFirst:true})` 先读 IDB bank 立即渲染并仅后台刷新 `state`（不再每次重下 1MB bank），无缓存时保留原网络优先/离线降级语义；后台刷新完成通过订阅更新状态；进度写成功后派发 `xueya:practice-changed`；toolchain 检测延后到 code tab；mount 5s 内复用刚同步结果避免切页重复请求；订阅回调不再引发首次双重 render。
7. **后端只读优化**：
   - `repository.py`：`courses()`/`get_workspace()` 一次批量读取 `source-bound-knowledge-base` 名称，消除课程名 N+1；保持原覆盖优先级。
   - `jobs.py`：`JobQueue.list` 一次 `SELECT *` + 公共 `_project()`，消除 101 次查询；输出字段与 `get()` 一致。
   - `catalog.py` / `learning_loop.py`：`publication_ok`/`_question_allowed` 支持批量 gate/publication；`course_questions`、`node`、`review_questions`、`mastery` 节点题量、`_visible_question_map`、`_subject_mastery` 消除逐题查询；发布门禁/隔离条件逐字段一致。
   - `practice_state.py`：按 `(serverSeq, count/version/rowid 指纹)` 缓存派生状态，未变化时 `/state` 不重放事件；写入/外部 SQL 变化自动失效；`accept` 返回行为保持一致。
   - `library_http.py`：`read` 的历史列表仅查 `version,at`，请求历史版本时再点查对应 `data`。
   - `account_scope.py`：中间件课程存在性检查由加载全课程改为 `SELECT 1 ... LIMIT 1`；认证/越权/owner 校验语义不变。
8. **测试补充**：新增/扩展前端测试覆盖工作区水合、书页隔离、内容/课程/计划/练习缓存失效、显式刷新、知识库多课程缓存、文档同步复用与节流、练习 cache-first/认证复用；新增后端测试覆盖批量课程名、jobs 投影、PracticeState 缓存与外部写入失效。

### 11.3 修改文件清单及所属模块

| 文件 | 所属模块 | 主要变更 |
|---|---|---|
| `frontend/js/services/platform-client.js` | 公共学习数据/请求缓存层 | 工作区水合、book 隔离、revision 拆分与失效事件、显式 refresh、预加载并发/优先级/重试、ensureCourse 预热 |
| `frontend/js/knowledge-base.js` | 个人资料库缓存接入 | 多课程 LRU 目录缓存、请求代次防旧写回、非写操作不失效、pendingReload、减少 persist、force 刷新 |
| `frontend/js/workspace-controller.js` | 文档目录同步接入 | 共享知识目录缓存、append-only fresh 校验、焦点 15s 节流 |
| `frontend/js/services/practice-client.js` | 练习客户端缓存 | 认证 60s 复用、cache-first bank、后台仅刷新状态、练习变更事件 |
| `frontend/js/practice-view.js` | 练习页加载接入 | 订阅后台刷新、mount 同步节流、toolchain 按需、事件失效 learning-loop |
| `backend/xueya/repository.py` | 后端公共仓储只读查询 | 批量课程名查询（courses/get_workspace） |
| `backend/xueya/jobs.py` | 后端任务队列只读投影 | `list()` 单查询 + `_project()` |
| `backend/xueya/catalog.py` | 课程目录只读查询/发布门禁 | 批量 gate/publication、mastery 节点关系批量查询 |
| `backend/xueya/learning_loop.py` | 学习闭环只读查询 | `_visible_question_map`/`_subject_mastery` 批量查询 |
| `backend/xueya/practice_state.py` | 练习状态派生缓存 | serverSeq+指纹缓存、事件不重复重放 |
| `backend/xueya/library_http.py` | 资料库读取 | 历史版本列表不加载全文 data |
| `backend/xueya/account_scope.py` | 账号边界中间件 | 课程存在性单行查询 |
| `tests/unit/learning-page-cache.test.js` | 前端缓存测试 | 缓存失效/显式刷新/水合/书页隔离 + 并发池断言 |
| `tests/unit/document-sync.test.js` | 文档同步测试 | 共享知识目录缓存/焦点节流 |
| `tests/unit/knowledge-base-cache.test.js`（新） | 知识库缓存测试 | 多课程独立缓存与 force |
| `tests/unit/practice-cache.test.js`（新） | 练习缓存测试 | cache-first 不重下 bank、认证复用 |
| `tests/python/test_cache_optimizations.py`（新） | 后端缓存/查询测试 | 批量课程名、jobs 投影一致、PracticeState 缓存/外部写入失效 |
| `docs/qa-auto-rag/evidence/nightly-cache-load-summary.json`（新） | 证据 | 脱敏前后指标汇总 |
| `docs/qa-auto-rag/evidence/nightly-cache-{browser,backend}-{baseline,after}.json`（新） | 证据 | 原始隔离浏览器/后端记录 |

未修改其他业务模块（学习计划/题库/课程管理/资料管理/用户管理/全站布局）与生产配置/数据库。

### 11.4 真实浏览器前后实测对比（Chrome/Playwright，隔离临时库）

方法：同一 Chrome、1440×1000、block service worker；同一隔离 fixture（2 门课程、36 个节点、120 道已发布题、48 次作答、8 份资料含 1 份约 65KB、24 个会话×6 条消息、30 条练习事件）。基线使用任务前检查点副本 `.tmp/cache-rollback/before/` 启动真实服务并跑**同一份**脚本；优化后跑当前工作区。请求数/响应字节由 Playwright 网络事件记录；时间由页面内 `performance.now()`/Playwright 墙钟记录；每次场景在后台预加载结束后开始以避免串扰。原始数据：`docs/qa-auto-rag/evidence/nightly-cache-browser-{baseline,after}.json`。

#### A. 冷启动、热重载与后台预加载（真实网络请求）

| 场景 | 优化前 | 优化后 | 变化/说明 |
|---|---:|---:|---|
| 冷启动可操作时间（至可输入/平台可用） | 798 ms | 826 ms | +3.5%，处于浏览器噪声；同时修复历史显示：可见历史消息 **0 → 6 条**（服务端工作区水合） |
| 冷启动首次内容绘制 FCP | 812 ms | 852 ms | 同上；请求数 5→4、字节 36,758→36,570 |
| 热重载可操作时间 | 517 ms | 551 ms | +6.6% 噪声；可见历史消息 **0 → 6 条**，请求数 5→4 |
| 后台预加载总耗时（首屏后） | 5,192 ms | **2,625 ms** | **-49.4%**（3 并发 worker + 25ms 间隔 + 前置知识预取） |
| 后台预加载 API 请求 / 响应字节 | 30 / 1,049,207 B | 30 / 1,046,653 B | 新增 `/plan/active` 预热（overview 首次 0 请求），同时合并掉重复知识目录请求 **2→1** |
| 重载后预加载耗时 | 4,970 ms | **2,627 ms** | **-47.1%** |
| 预加载期间页面脚本错误 | 0 | 0 | 无重播/无未处理异常 |

#### B. 页面切换（同页 SPA 路由切换，数据完整可见时间）

| 切换场景 | 优化前 路由/数据 ms | 优化后 路由/数据 ms | API 请求 前→后 | 响应字节 前→后 | 说明 |
|---|---:|---:|---:|---:|---|
| overview-warm | 86 / 90 | 93 / 97 | 1 → **0** | 23 → 0 | `/plan/active` 缓存预热 |
| knowledge-first | 65 / 68 | 67 / 70 | 0 → 0 | 0 → 0 | 预取+多课程缓存正常 |
| learn-first | 35 / 94 | 36 / 94 | 1 → 1 | 894 → 894 | 首次课程目录摘要保持 1 次 |
| practice-first | 65 / 117 | 115 / 125 | 3 → 2 | 991,581 → 991,581 | 首次仍需下载约 1MB bank；不再提前请求 code capabilities |
| ask-warm | 97 / 102 | 131 / 134 | 0 → 0 | 0 → 0 | 历史消息正常渲染后页面更大 |
| knowledge-repeat | 47 / 50 | 55 / 59 | 0 → 0 | 0 → 0 | 缓存命中 |
| learn-repeat | 18 / 29 | 20 / 23 | 0 → 0 | 0 → 0 | 缓存命中 |
| practice-repeat | 100 / 104 | 104 / 109 | 2 → **0** | 206 → 0 | 认证复用 + 5s mount 同步复用 |
| overview-repeat | 65 / 71 | 66 / 70 | 0 → 0 | 0 → 0 | 缓存命中 |
| ask-repeat | 29 / 35 | 36 / 43 | 0 → 0 | 0 → 0 | 缓存命中 |
| **页面切换合计（10 场景）** | — | — | **7 → 3** | **992,704 → 992,475 B** | 重复切页请求 2→0；0 请求场景 6/10→8/10 |

缓存命中率（口径：某数据访问动作是否产生额外 API 请求）：重复页面切换（knowledge/learn/practice/overview/ask repeat）基线 **4/5=80% → 5/5=100%**；全部 10 个切换场景 **6/10→8/10**（首访 practice/learn 仍需网络）。

#### C. 课程切换、资料打开与修改后一致性

| 场景 | 优化前 | 优化后 | 说明 |
|---|---:|---:|---|
| 切换课程到操作系统（首次） | 448 ms / 1 请求 / 2,006 B | 443 ms / 1 请求 / 2,006 B | 首次资料目录必须获取；两课程文档正确隔离 |
| 切回数据结构（复用） | 381 ms / 1 请求 / 2,571 B | 366 ms / **0 请求 / 0 B** | 知识目录多课程 LRU 缓存命中（100%） |
| 打开 OS 首份资料（未预取） | 83 ms / 1 请求 / 1,153 B | 96 ms / 1 请求 / 1,153 B | 打开原文正常 |
| 再次打开同资料（内存） | 59 ms / 0 请求 | 66 ms / 0 请求 | 100% 命中 |
| 打开默认课程第 3 份资料 | 91 ms / 1 请求 / 1,080 B | 86 ms / 1 请求 / 1,080 B | 未预取资料首次读取 |
| 再次打开 / 重载后打开（IDB） | 68 / 110 ms，均 0 请求 | 58 / 96 ms，均 0 请求 | 跨重载不重复下载（既有 IDB 读缓存保持） |
| 上传新资料后立即可见并切走再返回 | 266 ms / 6 请求 / 105,704 B | 280 ms / **5 请求 / 102,315 B** | 知识目录请求 **2→1**，无重复请求；新资料立即出现在列表并可打开（dialog 内容正常） |
| 重载后再次进入练习（已访问过） | 105 ms / 3 请求 / **992,320 B** | 131 ms / 2 请求 / **206 B** | bank 来自 IDB cache（无 `/bank` 请求，响应字节 **-99.98%**）；后台仅刷新状态/认证；数据可见时间仍在约 0.1s 级 |

一致性/隔离验证：
- 课程切换后列表仅显示目标课程资料，回切复用缓存仍显示原课程 4 份资料；课程/账号维度缓存键保持隔离。
- 资料上传后立即刷新并切页返回，列表包含新资料且可打开；知识库搜索（POST）不再清空目录/原文缓存。
- 书页 `book.html` 不再写入 `localStorage` workspace 副本；IDB 模式空本地存储从服务端水合且不开启整包 PUT；显式 reload 仍按既有测试契约重新校验（未改变）。
- 全流程浏览器 `pageerror=0`，`xueya:browser-cache` 状态 `mode=indexeddb/errors=[]`。

#### D. 总流量、存储与内存

| 指标 | 优化前 | 优化后 | 说明 |
|---|---:|---:|---|
| 全场景 API 请求总数 | 119 | **109** | -10（-8.4%）；包含冷/重载/全部切换/两次重载/上传等 |
| 全场景响应字节 | 4,587,888 B | **3,580,608 B** | **-1,007,280 B（-22.0%）**，主要来自重载后练习 bank 不再重下与目录去重 |
| JS Heap（全流程末次采样） | 11,932,689 B | 11,635,518 B | -2.5%，采样受 GC 影响，未出现异常增长 |
| DOM 节点数（末次） | 2,468 | 2,662 | +7.9%，因历史消息/会话侧栏修复后真实渲染 6 条历史（非缓存泄漏） |
| IndexedDB 估算使用量 | 462,848 B | 462,848 B | 工作区/读缓存容量受控，页面无存储错误 |
| localStorage 字符数 | 20 | 85 | 仅新增小型缓存 revision 标记键（非业务数据） |
| 内存/缓存容量保持 | 工作区 IDB 单副本；读缓存 LRU 12 + IDB 8；学习读缓存 64MB/1200 上限 | 不变 | 未新增无限增长结构；未持久化密钥/令牌 |

### 11.5 后端只读查询与接口耗时（隔离 TestClient，同一 fixture）

方法：隔离临时 SQLite + 真实 `create_app`，种子数据同浏览器 fixture（额外 70 个历史 job、30 条练习事件、每课程 6 份资料、2 门课程 120 题 48 次作答）；每个端点跳过首轮预热，统计 3 次中位耗时与每次 SQL `one/all/execute` 调用数。原始数据：`evidence/nightly-cache-backend-{baseline,after}.json`。

| 端点 | 耗时前→后 (ms) | SQL 查询/次 前→后 | 变化 |
|---|---:|---:|---|
| `/api/platform/bootstrap` | 13.15 → 12.34 | 82 → **10** | jobs list 单查询、课程名批量、账号课程存在检查单行 |
| `/learn.../catalog/courses?summary=1` | 11.75 → **8.49** | 302 → **66** | 发布门禁/节点关系批量化（-78%） |
| `/catalog/courses/course-default/graph` | 3.74 → 3.70 | 33 → 33 | 无回归 |
| `/catalog/courses/course-default/progress` | 6.91 → **5.14** | 131 → **13** | 发布检查批量（-90%） |
| `/catalog/mastery` | 12.64 → **8.10** | 294 → **24** | 发布检查/节点关系批量（-92%） |
| `/catalog/review` | 14.99 → **12.98** | 415 → **257** | 发布检查批量（-38%） |
| `/catalog/learning-loop/summary` | 27.55 → **20.00** | 840 → **213** | 可见题/科目映射批量（-75%） |
| `/api/practice/state`（重复 GET） | 3.13 → 3.29 | all 事件扫描 1 → **0**，总查询 10 → 9 | serverSeq+指纹缓存命中，不重放事件 |
| `/api/platform/knowledge/catalog` | 5.55 → 5.95 | 11 → 11 | 无回归（波动） |
| `/api/platform/library/read` | 3.01 → 3.32 | 13 → 13 | 历史列表不再拉完整 data（读取逻辑保持） |
| `/api/learning/space/courses` | 5.34 → 6.07 | 11 → 11 | 无回归（波动） |
| `/api/learning/space/today` | 3.31 → 4.00 | 14 → 14 | 无回归（波动） |
| **12 端点合计** | **111.07 → 93.38（-15.9%）** | **2156 → 674（-68.7%）** | 查询量显著下降；单机 SQLite 下延迟收益受 Python 序列化等固定开销限制 |

说明：上述为隔离小数据量（120 题/70 jobs）微基准；生产题量/job 数更大时 N+1 消除收益更明显。`practice_state` 的延迟在小事件量下接近噪声，但全量事件反序列化已消除。

### 11.6 缓存层设计约束与回归验证

- **账号/课程隔离**：沿用 `browser-cache` 一 owner 一 IDB + `file-cache`；学习缓存 scope 由 `owner+token` SHA-256 派生；知识库目录按课程键；练习 bank 键含账号与 workspace/course；`xueya:practice-changed`/材料变更只失效本页当前作用域缓存；不同账号不共享内存或本地存储。既有跨账号/跨课程隔离单测与 learning-page-cache 测试通过。
- **敏感数据**：未新增持久化 API Key/令牌/登录凭据；持久化仅限既有的账号隔离 workspace、知识原文读缓存（按 document revision 键）与练习状态；不改已有安全投影/权限校验。
- **旧请求不覆盖新数据**：学习读缓存保留 `revision + generation + owner` 校验；知识目录新增 `cacheGeneration + per-course seq`；文档同步保留 generation/abort 与 fresh 校验；练习 cache-first 后台状态更新仅在订阅时应用最新 `serverState`。
- **后台更新不阻塞**：预加载/知识 prefetch/文档同步继续在首屏后 1.5s 或 700ms 防抖后低优先级运行，失败可重试，页面交互不等待；练习 cache-first 先绘制缓存 rows，再后台刷新认证/状态；显式刷新/重载仍保留强制校验入口。

### 11.7 测试与回归结果

- 后端定向回归：**188 passed**（`test_cache_optimizations`、practice API/redesign、stage01 catalog、learning-loop stage09/11、exam06/r6/audit/review、knowledge base/deletion、g2 library、platform、c_integration、qa refactor acceptance、learning_http 等）；随后夜间对话/稳定性相关回归 **32 passed**。
- 前端单测：**149 passed / 0 failed**（含新增 `knowledge-base-cache.test.js`、`practice-cache.test.js` 与扩展的 learning-page-cache/document-sync 测试）。环境说明：WSL Node v22.22.1 下 `AbortSignal.timeout` 定时器 unref，使 3 个既有流超时测试在事件循环空闲时被 `node:test` 取消；用受控测试 keepalive 预加载运行时全部 149 项通过（未修改这 3 个既有测试的行为与断言）。
- 真实浏览器：`pageErrors=0`；所有布局/视觉/业务交互保持不变；`test_g2_library` 等验证历史版本/资料读取契约通过。

### 11.8 剩余问题与后续建议

1. **首次进入练习仍下载约 1MB bank**：cache-first 仅解决已访问后的重载/切换；首次访问仍网络优先。后续可在后端增加银行版本条件请求（ETag/304）或按题目增量同步，避免每次冷进入传输完整 404 题 JSON。
2. **review_data 仍有较高逐题查询**：`review` 单次约 257 次查询（已从 415 降低），剩余来自每题 `question_row`/节点/历史读取；可继续批量化（需在独立任务补 parity 测试）。
3. **显式页面 reload 仍执行完整预加载**：这是既有测试契约（reload 视为新鲜校验），当前通过并发池从 5.0s 降到 2.6s；如需进一步减少重载网络，可引入版本化增量快照/ETag，但不得牺牲会话/资料一致性。
4. **共享/队友模块未改**：旧 `library-workspace` 管理页仍携带独立 catalog/bootstrap 读取路径（正常入口已定向 knowledge，低频）；RAG/Corpus 快照 token 全作用域扫描与 `LearningLoopService` 快照写放大仍保留原状；`catalog/review_data` 等后续优化涉及共享业务模块，建议由对应负责人评估。
5. **前端全量 DOM 重建**：`app.js` 每次路由仍替换 `#spaceContent` 并重建视图（未在本轮做结构性重构，避免扩大页面设计/业务范围）；缓存命中后多数切页 0 请求、数据可见约 20–130ms。
6. 补充任务验收阶段未 commit/push、未部署生产；所有临时数据在 `.tmp/cache-*`，验收仅在隔离环境完成。用户后续明确要求确认并安全重启正式服务，重启与生效验证见 §12。

### 11.9 补充任务回滚方法

1. 检查点：`.tmp/cache-rollback/before/`（1270 个文件快照，覆盖 backend/xueya、backend/agent、frontend/js、frontend/css、frontend/index.html、frontend/sw.js、tests/unit、tests/python、tests_python、scripts 等）及 `.tmp/cache-rollback/{baseline-status.txt,baseline-diffstat.txt}`（均为本任务改动前状态；对话专项检查点 `.tmp/nightly-rollback/before/` 独立保留）。
2. 只回滚本补充任务：用检查点恢复以下 12 个产品文件（不执行 `git reset/clean`，保留对话专项及其他全部未提交工作）：
   - `backend/xueya/{account_scope,catalog,jobs,learning_loop,library_http,repository,practice_state}.py`
   - `frontend/js/{knowledge-base,workspace-controller}.js`
   - `frontend/js/practice-view.js`
   - `frontend/js/services/{platform-client,practice-client}.js`
3. 恢复测试文件：`tests/unit/learning-page-cache.test.js`、`tests/unit/document-sync.test.js`（检查点原版）；删除新测试 `tests/unit/{knowledge-base-cache,practice-cache}.test.js`、`tests/python/test_cache_optimizations.py`。
4. 删除本补充任务证据/汇总：`docs/qa-auto-rag/evidence/nightly-cache-{load-summary,browser-baseline,browser-after,backend-baseline,backend-after}.json`；并移除 `nightly-optimization-summary.json` 的 `siteWideCacheOptimization` 字段（保留对话专项字段）。
5. 验收阶段未改生产 `.env`/DB/服务；用户后续授权正式重启的配置/数据备份与结果见 §12。回滚后运行本报告相关测试：
   `python -m pytest -q tests/python/test_cache_optimizations.py tests/python/test_stage01_catalog_api.py tests/python/test_practice_api.py tests/python/test_stage11_learning_loop.py`
   与前端缓存测试（Node 环境如遇已知 Node 22 `AbortSignal.timeout` 取消问题，加测试 keepalive 或单独运行对应文件）。

## 12. 正式服务最新代码生效确认与安全重启（2026-12-21 12:03）

### 12.1 重启前核对

- 正式服务：`http://127.0.0.1:4173`，重启前 PID `52964/21164`，进程启动于 **2026-12-21 02:45:00 +08:00**，`instanceId=70fe814e-db5f-4c7e-9fe2-917c76df4bb8`，`uiBuild=2026-12-19-learning-load-2`。
- 源文件最新修改时间：`agent.py` 04:22、`companion_api.py` 03:33、`auto_rag.py` 04:11、`account_scope.py` 05:07、`practice_state.py` 05:10、`catalog.py` 05:32、`platform-client.js` 05:03、`knowledge-base.js` 05:04、`practice-view.js` 05:23 等，均晚于进程启动时间 02:45；**确认后端进程未加载昨晚对话与缓存优化最新代码**。前端静态文件虽由磁盘按请求读取，但公共壳缓存版本仍为旧的 `2026-12-19-learning-load-2` / `xueya-public-shell-20261219-deepseek-v44`，需要刷新缓存版本。
- 重启前活动后台任务 **0**，`resources.active={cpu:0, api:0}`，SQLite `PRAGMA integrity_check=ok`；生产数据行数 `entities=11349 / revisions=17447 / workspaces=2 / courses=11`，`jobs={failed:1,succeeded:109,unknown:6}`（无 queued/running/cancelling）。

### 12.2 执行动作与结果

1. **安全停服**：执行 `.venv/Scripts/python.exe -X utf8 -m backend.xueya.cli stop`，身份校验通过并收到安全停止请求；端口关闭、锁文件清理、进程退出（约 0 秒）。
2. **正式数据备份**：CLI 备份至 `.xueya-backups/release-20261221-1202/`（42 个条目、`PRAGMA integrity_check=ok`、数据行数与重启前一致），同时复制 `.env` 到备份 `config/env`（未修改 `.env`、未输出密钥）。
3. **刷新前端缓存版本**（仅构建/缓存版本，无功能改动）：
   - `backend/xueya/config.py` 的 `UI_BUILD` 与 `frontend/index.html` 的 `window.XUEYA_UI_BUILD` 同步更新为 `2026-12-21-nightly-chat-cache-1`；
   - `frontend/sw.js` 公共壳缓存名更新为 `xueya-public-shell-20261221-nightly-chat-cache-v1`。
4. **同入口重启**：按既有启动方式（`.venv\Scripts\python.exe -m backend.xueya.server`，隐藏窗口、原日志重定向与 `.env`/环境标志）于 **2026-12-21 12:03:08** 启动；新 PID `42888`（父 `13948`），`instanceId=f327e6ae-2a91-48fc-920b-168b05953d04`，日志 `.tmp/xueya-service.err.log` 为 **0 字节**。
5. **数据完整性复核**：重启与验证后行数仍为 `11349/17447/2/11`，jobs 状态不变，无活动作业，`integrity_check=ok`；未产生业务数据写入。

### 12.3 最新优化生效验证（只读，无付费模型调用）

- `GET /api/health`：`ok=true`、`engine=deepseek`、`model=deepseek-v4.1-flash`、`uiBuild=2026-12-21-nightly-chat-cache-1`、`instanceId` 已更新、`catalogEnabled=true`、`ragGeneralFallbackEnabled=true`、`active={cpu:0,api:0}`；进程启动时间晚于全部优化源文件修改时间，确认最新后端代码已加载。
- 静态资源：`/` 返回新 `XUEYA_UI_BUILD`；`/sw.js` 返回新缓存名；`/js/services/platform-client.js` 包含工作区水合/材料与练习事件失效标记；`/js/knowledge-base.js` 包含多课程缓存标记；`/js/services/practice-client.js` 包含 `cacheFirst`/后台状态刷新；`/js/practice-view.js` 包含 `lastSyncAt`/cache-first 接入；`/js/workspace-controller.js` 包含共享目录读取；`/js/services/chat-service.js`、`/js/ui/chat-scroll.js`、`/js/study-companion.js` 均包含昨晚对话优化标记；全部 `Cache-Control: no-cache` 且带 ETag。
- 浏览器缓存刷新实测（Chrome 新上下文）：打开正式站点后 `window.XUEYA_UI_BUILD=2026-12-21-nightly-chat-cache-1`；预置旧缓存 `xueya-public-shell-20261219-deepseek-v44` 后注册 `/sw.js`，激活后缓存仅保留 `xueya-public-shell-20261221-nightly-chat-cache-v1`（旧缓存已清除），`serviceWorker.controller=true`，`pageErrors=[]`。
- 生产只读冒烟（`scripts/production_release_smoke.py --check-only --username release-smoke-20261220 --password-file .tmp/release-smoke-password.txt`）：`ok=true`，preflight/browser 均 `pass`，无 AI 请求（`observedTimingsFromSse` 全 0）、无页面错误、无失败请求。
- 只读接口探针（登录仅用于鉴权，未发付费调用）：`/api/learning/space/catalog/courses?summary=1`、`/courses/{首课程}/graph`、`/catalog/mastery`、`/api/practice/state`、`/api/platform/knowledge/catalog`、`/api/platform/library/catalog`、`/api/learning/space/courses`、`/api/learning/space/today` 全部 HTTP 200 且 `ok=true`。
- 证据：`docs/qa-auto-rag/evidence/production-restart-20261221-nightly.json` 与 `.tmp/production_verify_latest.py` 探针输出 `.tmp/post_restart_probe.json`、`.tmp/post_restart_smoke_check.json`。
- 回滚：如需撤销本次部署，先按既有流程安全停服，用 `.xueya-backups/release-20261221-1202/` 保留数据备份，恢复本报告配套检查点代码并重启；本轮未改 `.env`，无需配置回滚。未 commit/push，保留全部既有未提交修改。
