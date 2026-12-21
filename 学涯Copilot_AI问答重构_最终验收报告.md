# 学涯 Copilot AI 问答重构 · 最终验收报告

日期：2026-12-19（Asia/Shanghai）  
验收范围：隔离服务、真实浏览器、授权 API 小样本、后端/前端全量回归、配置与文档一致性  
代码状态：保留全部既有未提交改动；**未 commit、未 push、未部署，未删除任何用户数据**

> **收尾更新（2026-12-19 晚）**：后续已获明确 Embedding 授权，新版 6 篇指南已应用到 `docs/guide/`，小涯指南索引已增量重建（复用 101 条旧向量、仅新增 39 条变更切片，`--check` 通过）；隔离测试外部 API 控制也已补齐并验证。最新状态、验证结果与回滚准备见 [学涯Copilot_AI问答重构_交付收尾报告_2026-12-19.md](学涯Copilot_AI问答重构_交付收尾报告_2026-12-19.md)。本报告中“指南未写回、索引未重建、唯一失败”等描述属于当时的收尾前历史状态，已由收尾报告更新。

## 1. 结论摘要

本轮在隔离服务（127.0.0.1:4199）和真实 Google Chrome 中完成了主 AI 助手与小涯的验收，并修复了验收中确认的问题。最终结果：

- **完整后端回归：1342 passed / 7 skipped / 0 failed（1078.56s，约 17 分 58 秒）**（命令与日志见第 7 节）。
- **完整前端回归：94 passed / 0 failed**（`test-results/final-acceptance-2026-12-19/frontend-test.log`）。
- 主问答真实浏览器验收通过：SSE 流式、Markdown、表格、代码块、公式、来源点击、连续追问、取消生成、三个开关及状态持久化、严格资料优先于联网、资料生成中失效时撤回正文。
- 小涯真实浏览器验收通过：系统指南问答与来源弹窗、页面跳转、历史追问、独立技术问题（Java）走通用回答、Markdown/代码/公式安全渲染、`not_found`、`unavailable`。
- 资料库：上传 → 解析 → 人工确认 → 默认可用于问答（本轮修了默认范围被浏览器预览来源挤空的缺陷）；新资料“未建立向量索引”与旧向量“已有缓存，当前模型不匹配”的状态提示、手动“建立向量索引”入口已实测；未建立/未重建任何付费向量索引。
- 深度思考：当前 `.env` 已设置 `AI_THINKING_CAPABILITY=enabled`（`load_config` 验证 capability=enabled、disabled=false，模型 deepseek-v4.1-flash）；真实开启后出现真实 reasoning/“已思考”，默认关闭时不出现“已思考”面板。
- 图片问答：当前**不可用且诚实失败**。隔离实测 `POST /api/learning/chat/respond` 返回 HTTP 400、`error="IMAGE_MODEL_NOT_CONFIGURED"`；`image_model="mimo-v2.6-flash"` 但 image API Key 未配置、无独立 image base URL，主模型也不在图像能力集合中。未调用任何视觉/OCR/其他模型。

**必须同时阅读的限制与披露：**

1. **意外调用 5 次 embedding（授权外）**：做小涯真实系统指南问答时，其混合检索自动使用了本机已配置的 Moark 查询向量服务。隔离账本确认 5 次 `moark-qwen-embedding` 成功调用，共 170 prompt tokens（16:59–17:05）。这超出了仅 deepseek-v4.1-flash 的授权；发现后立即停止真实小涯请求，未再触发。另有上一阶段已披露的 1 次 embedding 测试事故。
2. **更新后的用户指南暂未写回 `docs/guide`**：6 篇更新稿已完整归档在 `test-results/final-acceptance-2026-12-19/updated-guide-docs/`。写回会使已提交的小涯指南向量索引失效（39 个变更切片 / 17,243 字符，需 Moark embedding 重建）；未获额外 embedding 授权（请求授权 120 秒无回复），因此把 `docs/guide` 恢复为 HEAD 以保持 committed index 与 `test_committed_vectors_match_docs` 一致。**当前应用内小涯仍读取旧指南索引**，这是本次唯一未直接落地的用户文档更新；`docs/api-contracts.md` 的契约更新已保留。
3. 旧向量索引不匹配、严格模式 ASCII 紧邻引用等边界见第 8 节“遗留与未验证”。

## 2. 隔离环境与真实浏览器方法

- 服务：`backend.xueya.server.serve()`，由 `.acceptance/run_isolated.py` 启动；`PORT=4199`，`XUEYA_DATA_DIR=<repo>/.acceptance/data`，`TAVILY_API_KEY=''` 覆盖为空白，`XUEYA_AUTO_IMPORT_DEMO/STACK/CORPUS=0`，不碰生产 `.xueya-data`。
- 浏览器：系统 Google Chrome `C:\Program Files\Google\Chrome\Application\chrome.exe`，由 Playwright 同步 API 驱动（headless，1440×1000/1100）。本机必须把 `TMP/TEMP/TMPDIR` 指向可写目录（`.acceptance/tmp`），否则 Playwright/SQLite 临时文件失败。
- 测试账号：隔离库内注册的 synthetic 本地账号 `acceptance-admin`；登录、上传、确认、切换开关、追问、点击来源均在真实 UI 中执行。
- 资料：通过真实“资料上传”对话框上传 `acceptance-stack-queue.md`（373 B，7 切片）→ 状态“待人工校正与确认” → UI 勾选并“确认当前修订” → “已确认，可检索”；**没有**确认“建立向量索引”。
- 旧向量不兼容模拟：只修改隔离库中该资料的 `embeddingIdentity=legacy-embed-2b/dimension=2048` 与 `indexStatus=ready`。生产数据与其他课程未动。
- 真实浏览器脚本在执行期间位于 `.acceptance/`（临时目录，已清理；关键脚本已归档到 `test-results/final-acceptance-2026-12-19/scripts/`）；结构化结果见 `test-results/final-acceptance-2026-12-19/browser-acceptance.json`，截图见同目录 `screenshots/`。

## 3. 真实 API 用量与合规披露

数据源：`.acceptance/data/workspace.sqlite` 的 `invocations` 账本；摘要见 `test-results/final-acceptance-2026-12-19/api-usage.json`。

| provider | 记录数 | 状态 | prompt tokens | completion tokens | total tokens | 说明 |
|---|---:|---|---:|---:|---:|---|
| deepseek（opencode go deepseek-v4.1-flash） | 33 | 26 succeeded / 7 unknown | 32,422 | 7,324 | 39,746 | 含主回答、严格生成/审核/修复、自动推荐追问；unknown 为取消/断连等未确认计费记录 |
| moark-qwen-embedding | 5 | 5 succeeded | 170 | 0 | 170 | **授权外**；小涯指南混合检索自动调用 |
| 合计 | 38 | — | 32,592 | 7,324 | 39,916 | DeepSeek 的 list_cost 合计 0.00788416（账本 cost 字段为 0） |

- 上一阶段另有 4 次 deepseek-v4.1-flash 探测（augmented 1、strict 2、deepThink 1）记录在旧交付报告 7.5，不在本隔离账本内。
- **未调用 Tavily、OCR、其他文本模型**；`webSearch=true` 实测时隔离服务返回“联网搜索服务未配置”，没有外部网页检索；未确认任何向量索引重建，未调用付费索引。
- **embedding 事故说明**：小涯系统指南的 `GuideKnowledge` 混合检索在 `_embedding_usable()` 成立时会用配置的 RAG embedding 生成 query 向量；隔离服务保留了真实 embedding 配置，且 committed guide index 身份（Qwen3-VL-Embedding-8B / 4096 / moark-qwen-text-v2）与之匹配。此前验收要点只警惕了课程资料向量索引，遗漏了小涯指南的同路径调用。发现后没有再进行真实小涯指南请求；并停止一切真实 API 调用。若后续要重建指南索引，仍需单独授权。
- 配置变更：仅向本机 `.env` 追加 `AI_THINKING_CAPABILITY=enabled`；未输出或修改其它密钥。

## 4. 真实浏览器验收结果矩阵

| 项目 | 实测结果 | 证据 |
|---|---|---|
| 登录 / 新建账号 | 真实 UI 注册并登录隔离账号；刷新后会话正常 | 01 探索截图（未全部归档） |
| 默认资料增强（真实） | 提问“对比栈和队列 + Markdown 表格 + Python 代码 + 循环队列 LaTeX + 标注来源”：耗时 11.94s，正文从 0 渐进到 1500 字符，停止按钮存在；表格 1、代码块 1、MathML 节点 7、公式块 2；3 个来源 chip，编号 [1][2][3] | `screenshots/09-final-rich-answer.png` |
| 引用点击 | 点击 [1] 打开“回到原文”弹窗：标题 acceptance-stack-queue.md、位置“栈 · 字符 17–51 · v4”、原文引用正确 | `screenshots/10-citation-dialog.png` |
| Markdown / 公式 / 代码 | `\bmod` 不再原文泄漏，显示 “mod”；公式块文字颜色 rgb(23,33,58) 于 rgb(244,246,252)，对比清晰；表格/代码块语义渲染 | 同上；CSS 计算值见下方 |
| 连续追问（真实） | 同一会话追问“QueueSize 改为 8，队满条件？”：请求 history=2（含上一轮 user+assistant），回答 “(rear + 1) % 8 == front … [1]”，来源 1 个，scope/default | `browser-acceptance.json` mainFollowUp |
| 深度思考（真实开启） | 请求携带 deepThink=true，回答显示“已思考（用时 4 秒）”；展开后真实 reasoning 由确定性 SSE 核验（内容显示、折叠→展开可见）；关闭后无思考面板/无不实“已思考” | `screenshots/12-deepthink-answer.png`、`30-deepthink-panel-open.png` |
| 仅资料 + 联网同时开（真实） | 请求 sourcePolicy=strict、webSearch=true；返回 2 个来源、answerStatus=answered；提示“严格资料模式仅依据指定资料，本轮未联网；回答不包含网络内容。”，未使用网页来源 | `browser-acceptance.json` mainStrictAndWeb；修复后来源映射 [1]→栈、[2]→队列 |
| 仅资料后的来源顺序 / 重复编号 | 修复后真实复测：inline [1] 栈/LIFO 对应 chip [1] 栈（字符 17–51），[2] 队列/FIFO 对应 chip [2] 栈 > 队列；中文紧邻 [1] 不再重复追加尾部 [1] [2]。缓存命中原 v2 旧答案曾再次显示重复尾注，故缓存版本升 v3 作废旧条目（fresh 生成由回归测试锁定） | tests: `test_strict_chinese_adjacent_citation_is_not_duplicated`、`test_strict_answer_cache_version_invalidates_pre_fix_cached_duplicates`；见第 6 节 |
| 三开关与持久化 | 联网搜索/深度思考/仅资料默认 aria-pressed=false；打开深度思考+仅资料后 reload 仍为 true，存储写在 `xueya-copilot-workspace-v3:<account>` 的当前课程；关闭后恢复 false | `browser-acceptance.json` switchPersistence |
| 联网搜索（真实，服务未配置） | 请求 webSearch=true；回答明确“联网搜索服务未配置……无法获取或核实近期动态，不做猜测”；提示“未执行外部检索；本轮回答不包含实时网页依据”；无网页来源 | `screenshots/15-web-not-configured.png` |
| 取消回答（真实） | 流式生成中点击“停止生成”：最终文本“已停止生成。你可以修改问题或重新发送。”，data-answer-status=cancelled，无来源 chip、无“已思考”残留，发送按钮恢复 | `screenshots/16-cancel-real.png` |
| 新上传资料状态 / 索引入口 | 上传后“待人工校正与确认 / 向量索引 未建立”；确认后“已确认，可检索”；展开“处理”→“建立向量索引”，弹窗显示 Qwen3-VL-Embedding-8B、7 切片、可复用 0、需计算 7、外部费用确认；**未确认**、未调用 | `screenshots/04-knowledge-after-upload.png`、`06-knowledge-confirmed.png`、`08-old-index-status-dialog.png` |
| 旧向量索引不兼容 | 资料行显示“已有缓存，当前模型不匹配”；检索自动降级关键词并显示“部分或全部课程资料尚未建立与当前模型匹配的向量索引，本轮使用关键词检索。”；真实问答仍成功并引用原文 | `screenshots/08-old-index-status-dialog.png`、09 中提示 |
| 图片问答门控（实时 HTTP） | 认证会话 POST `/api/learning/chat/respond` → HTTP 400，error=IMAGE_MODEL_NOT_CONFIGURED；未触达任何模型 | browser-acceptance.json imageGate |
| 小涯系统指南（真实） | “错题本在哪里查看？”→ route=system、engine=guide-rag、status=ok；答案含 #space/review 与分类入口；2 个页面按钮跳转 `#space/review`；展开“系统百科依据 5 处”并点来源 → “回到原典/原文”弹窗显示真实指南 quote；回答为安全富文本（不再裸露 ** 与 -） | `screenshots/21-companion-rich-system.png`、`22-companion-source-dialog.png` |
| 小涯页面/历史追问（真实） | 在 #space/review 页问“那学习计划在哪里设置？”：请求 history=2（user/assistant）且 page=#space/review；route=system、返回学习计划与计划管理入口及来源 | 真实回合记录；后续修复分类后回归 |
| 小涯普通学习题（真实） | “Java 怎么设置线程优先级？”在已有系统问答历史后，修复后 route=general、engine=general-chat、status=ok；回答含 Thread.setPriority、1–10、MIN/NORM/MAX、3 个代码块；无课程/指南来源；无未收录误判 | `screenshots/23-companion-java-general.png` |
| 小涯 Markdown / 代码 / 公式（真实） | “用 Markdown 给快速排序 Python 代码 + LaTeX 平均复杂度”：route=general，rich=true，代码块 1、MathML 节点 7、公式块 1，无原始 ** 标记 | `screenshots/24-companion-rich-code-math.png` |
| 小涯 not_found / unavailable（Route 受控） | not_found：显示“系统指南未收录”、保留白名单“功能总览 →”、无编造；unavailable：is-error 状态、meta“回答未完成 · 通用问答暂不可用”、固定不可用文案；均不崩溃 | `screenshots/25-companion-not-found.png`、`26-companion-unavailable.png` |
| 小涯降级/取消 | 本轮未单独做真实小涯错误/取消；接口层测试（T24 等）覆盖 guide 本地降级、general unavailable 与停止逻辑；主问答取消已真实执行。小涯为一次 POST 返回，不走 SSE 逐字流 | 后端测试 + 代码边界 |
| 确定性浏览器边界（Playwright route） | 非连续编号压缩后 chips [1]/[2]，点第二个打开“循环队列”正确来源；摘录修复显示“服务器逐字核对后的原文摘录，未将未核验正文发布”；stale 用撤回说明替换旧流正文、0 chip、data-answer-status=stale；思考面板折叠→展开显示 reasoning | `screenshots/27-nonconsecutive-chips.png`、`28-repair-notice.png`、`29-stale-retracted.png`、`30-deepthink-panel-open.png` |
| CSS 回归检查 | 作用域修复后：`.e4-rich .formula-block` 继承浅色 rgb(236,234,228)（exam408 暗底恢复正常）；`.rich-content .formula-block` 为 rgb(23,33,58)/rgb(244,246,252) | 实时 computed style |
| 配置实测 | model=deepseek-v4.1-flash，thinking capability=enabled，answer_thinking_disabled=false；image_model=mimo-v2.6-flash，has image key=false | 配置读取（未输出密钥） |

## 5. 发现并修复的问题（含根因与回归）

| # | 问题与用户可见影响 | 根因 | 修复与验证 |
|---|---|---|---|
| F1 | 上传并确认资料后，主问答仍回答“没有可用课程资料”，不引用已确认资料 | 前端默认把内置示范 `viewLearning.sources`（source-1 等）放进 `request.sources`；平台分支把顶层 `request.sources` 当排他范围，`current_library` 被过滤空；同时聊天页 `state.documents` 未同步服务端资料，未发送 `documentIds` | `backend/xueya/agent.py`：默认全授权范围仅由显式 `documentIds` 或显式 `context.library` 收窄，顶层预览 sources 不再当筛选；`frontend/js/workspace-controller.js` 新增静默 `syncDocuments()`，并在 `app.js` 提问前/行内提问前同步，默认发送可用 documentIds/scopeKind=default。真实浏览器复测立即返回 3 个引用；`test_preview_sources_do_not_hide_default_authorized_course_material` |
| F2 | 非连续引用（如 [1] 与 [3]）与来源列表编号错位/跳号 | `sanitize_citations` 只删越界、不压缩编号；来源只保留已引用项 | `qa_policy.sanitize_citations(..., compact=True)` 按最终来源顺序把代码外引用重排 1..K（代码内不动），`citedSources=[1..K]`；前端 chip 显示 [n] 前缀；`test_nonconsecutive_citations_are_compacted_and_map_to_cited_sources` + 浏览器 route 验证点击第二个 chip 对应原第 3 来源 |
| F3 | 严格资料回答中 [1] 是“栈”，chip [1] 却是“队列”来源 | strict 成功/cached/repair 分支把 done.sources 按 evidence 检索顺序重写，而非 result.sources / 最终正文编号顺序 | strict 四条路径（final/cache/repair/空）按 result.sources 顺序构建 ordered sources；真实复测 [1] 栈、[2] 队列一致；独立复核另探针确认多来源、finalize repair、cache 顺序 |
| F4 | 严格叙述正文出现重复引注尾注（正文已写 [1][2]，文末又补 [1] [2]） | strict 重映射正则用了 `(?<![\w])`，Python 中中文字符也属 \w，导致“元素[1]”不被识别、cited 为空后追加尾部引注 | `backend/agent/answer_policy.py` 改用 ASCII 标识符边界 `(?<![A-Za-z0-9_])`；`test_strict_chinese_adjacent_citation_is_not_duplicated`；因旧缓存仍返回重复尾注，`answer_cache.PROMPT_VERSION` 升为 `answer-cache-v3` 作废旧条目，契约同步更新 |
| F5 | 摘录修复结果仍标 `semanticReview="claims-and-prose"`，夸大为整段正文已审 | repair 分支固定回写 claims-and-prose | repair 路径（failfast/finalize/cache hit）`verification="repaired-excerpts"` 时 `semanticReview="excerpt-repair"`；UI 明示“服务器逐字核对后的原文摘录，未将未核验正文作为答案发布”；`test_early_review`、浏览器 mock、契约同步 |
| F6 | 生成中资料失效/修改时，done 仍携带先前生成的旧正文（只清引用），且继续展示旧答案 | augmented catch stale 分支把 `sanitize_citations(raw,0)` 的旧正文作为 answer 返回 | 返回固定撤回说明“资料在生成过程中发生变化，已停止生成并撤回本轮正文与引用…”，sources/sourceObjects/citedSources=[]，verification=not-generated，STALE_EVIDENCE notice、不缓存；前端 final done 覆盖旧流正文；新 stale 测试改为**先流出一个 content 再改源**（并断言存在 content 事件），T11 也断言旧句不存在；浏览器 mock 验证旧正文消失、0 chip、stale |
| F7 | 公式块暗底/浅底低对比、`\bmod` 等显示原文；关闭深度思考后仍残留“已思考”面板 | 公式块背景浅色但继承暗主题文字；数学符号白名单缺 bmod 等；流结束后 `ai.progress` 未清，重渲染把其当作思考内容 | math 符号表补齐 bmod/div/equiv/ne 等；公式块颜色仅作用 `.rich-content .formula-block`；`app.js finally` 始终删 `ai.progress`；真实/模拟验证（F7 的 exam408 暗色回归由独立复核指出后已改为作用域限定并实测） |
| F8 | 小涯回答直接显示原始 Markdown（**、-、代码/公式不渲染） | `study-companion.js` 直接 `escape(row.text)` 填入 `<div>` | 使用 `XueyaRich.render(row.text,{allowedUrls:[]})` 安全渲染（模型输出链接不可点，页面按钮仍只来自白名单 links），新增 companion rich CSS；真实快速排序答案 1 代码块 + 7 MathML 节点、无 ** 泄漏 |
| F9 | 小涯系统问答之后，独立的“Java 怎么设置线程优先级？”被判为系统指南未收录 | `is_system_question` 把长度≤36 的所有问题当 follow-up，再因上一问是系统问题继承 system；Java 题被上一问“学习计划在哪里设置”污染 | 收紧 follow-up 正则；独立技术/学习题（java/python/tcp/算法/线程/排序等）在非明确系统问句时不再继承系统历史；`test_companion_independent_question_after_system_history_stays_general`；真实复测 route=general |
| F10 | 复审发现：公式颜色全局污染 exam408；四位越界 [1000] 未清理；sync 后旧选择范围仍发送造成空检索 | 全局 CSS 选择器；引用正则限制 \d{1,3}；`syncDocuments` 未清理失效选择/localStorage scope | 颜色限定 `.rich-content`；引用正则改 \d+ 并补 `test_nonconsecutive_sanitizer_removes_four_digit_out_of_range_marker`；sync 后按可用文档清理 selectedDocuments 与 per-session scope，全部文档消失则移除 scope；独立复核确认无越课程/扩权 |
| F11 | 更新 docs/guide 后 committed guide vectors 与文档不一致（全量首个唯一失败） | 用户指南更新改变了 39 个已索引切片；需要 Moark embedding 重建 | 未获额外授权，不重建；将 6 篇更新稿与 patch 归档 `updated-guide-docs/`，docs/guide 恢复 HEAD；`test_committed_vectors_match_docs` 复测通过；完整后端最终全量重跑结果见第 7 节 |

## 6. 配置核查（深度思考、图片、向量）

- **DeepSeek V4.1 Flash 深度思考**：`.env` 追加 `AI_THINKING_CAPABILITY=enabled`。`load_config()` 实测：`model=deepseek-v4.1-flash`、`answer_thinking_capability=enabled`、`answer_thinking_disabled=false`。UI 的深度思考开关仍默认关闭且持久化；开启后请求体 deepThink=true，实际返回“已思考（用时 4 秒）”，此前的真实探测 deepThinkApplied=enabled、reasoning 135 字符；内部审核/Planner 不启用 reasoning。关闭时不再出现“已思考”。
- **图片问答**：当前 `image_model=mimo-v2.6-flash`，但 `has_image_key=false` 且无独立 image base URL；主模型不在视觉能力集合中，故不把图片发给文本主模型。实时端点返回 `IMAGE_MODEL_NOT_CONFIGURED`（HTTP 400）。启用方案：在 `.env` 配置 `IMAGE_BASE_URL`、`IMAGE_API_KEY`、一个真正支持视觉的 `IMAGE_MODEL` 后重启，或使用本身支持视觉的主模型；并重新验收图片链路。未调用任何视觉/OCR 模型“验证”。
- **新上传/旧向量**：新上传为“待人工校正与确认”，人工确认后可检索；向量索引是另行操作，需在“处理”中手动“建立向量索引”，弹窗列出片段、可复用、需计算数及外部费用确认。旧模型/维度显示“已有缓存，当前模型不匹配”，检索自动关键词降级，不自动重建、不自动付费。实测未确认建索引。

## 7. 最终测试结果与命令

- 最终后端全量（**所有代码修复之后**）：
  - 命令（隔离 TMP、跳过真实 embedding）：
    `${env:TMP='<repo>/.pytest-tmp'; ...; COMPANION_SKIP_REAL_EMBED='1'; .venv\Scripts\python.exe -m pytest -q --tb=short -rf > test-results/final-acceptance-2026-12-19/backend-pytest.log}`
  - 结果：**1342 passed / 7 skipped / 0 failed（1078.56s，约 17 分 58 秒）**
  - 日志：`test-results/final-acceptance-2026-12-19/backend-pytest.log`。
- 历史尝试：`backend-pytest-first-attempt.log` 为 **1339 passed / 7 skipped / 1 failed**（唯一失败 `test_committed_vectors_match_docs`，因 docs/guide 更新未重建向量索引；归档更新稿并恢复 docs/guide 后该测试单独通过，最终全量已重跑）。
- 前端全量：`node scripts/test.js --frontend` → **94 passed / 0 failed**，日志 `frontend-test.log`（在所有 JS/CSS 修改后重跑）。
- 定向回归（最终轮）：
  - `tests/python/test_final_acceptance_fixes.py`（新增 9 项：引用压缩/中文紧邻/越界/缓存版本、预览 sources 不挤空默认范围、strict 优先于 augmented/web、stale 流中撤回、companion 分类等）+ `test_early_review.py` + `test_answer_cache.py`：**18 passed**。
  - strict/narrative/repair 相关子集（T07/T08、early_review、fast_qa、fast_mode、narrative）：**20 passed**。
  - 独立复核者（只读）运行：目标后端 60 passed；前端 93 passed（其运行早于最后 2 个新测试/1 个前端相关变更，非最终计数）；另探针确认多来源 strict 顺序、finalize repair、cache、stale 首段后撤回等。
  - `test_committed_vectors_match_docs` 复测通过；CSS 实测 exam408 与 rich-content 作用域符合预期。
- 7 个 skipped 是环境/可选真实集成测试（如真实 embedding 必须显式 opt-in）；本轮未启用，不做真实调用。

## 8. 遗留、未验证与观察

1. **指南更新未写回**（F11）：更新稿在 `updated-guide-docs/`，应用内小涯仍读取旧指南索引。若你授权一次 Moark embedding 重建（39 个切片 17,243 字符），可应用更新稿并重跑 `test_committed_vectors_match_docs` 与全量测试；否则需接受应用内指南暂为旧版。
2. **授权外 embedding 5 次**（见第 3 节）；无法撤销，已停手并披露。重建指南索引同样需要新的 embedding 授权。
3. **旧向量索引**没有重建：这是设计上的手动/需确认外部费用操作；真实旧向量数据由隔离模拟，非生产数据。运行时用户需自行点击“建立向量索引”。
4. **图片问答**不可用，需配置独立视觉 provider；未验证任何图片真实问答质量。
5. **小涯的真实 not_found / unavailable / 模型失败降级**本轮以确定性 route mock + 接口测试验证，未故意制造真实模型故障；主问答真实取消已验证，小涯仅检查代码/接口测试，未单独在浏览器触发取消。
6. **严格模式 ASCII 紧邻引用边界**（如 AVL[1]）仍可能追加尾部重复 [1]，是为避免误改 C++ 下标的既有取舍；中文紧邻（元素[1]）已修复。行内代码保护仅支持反引号，波浪线围栏等为既有边界；文档契约已注明。
7. **性能观察**：`syncDocuments` 为让默认范围及时包含新确认资料，每次 ask/行内问前做一次 documents 同步（含 chunks）并持久化；无节流/ETag。同步失败不会阻断提问；后续可做成按上传事件标脏/复用版本以降低开销（非阻断，本轮未做）。
8. 隔离新账号页面控制台有若干 `/api/learning/space/catalog/*` 400 请求，属于其他学习空间模块，未影响 AI 问答验收；本轮未归因、未修改。
9. 未 commit、未 push、未部署；旧备份/旧报告/既有未提交改动保留。

## 9. 证据与交付物

- 本报告：`学涯Copilot_AI问答重构_最终验收报告.md`
- 结构化浏览器验收：`test-results/final-acceptance-2026-12-19/browser-acceptance.json`
- 真实 API 用量/合规账本摘要：`test-results/final-acceptance-2026-12-19/api-usage.json`
- 最终后端日志：`test-results/final-acceptance-2026-12-19/backend-pytest.log`（首轮失败留档 `backend-pytest-first-attempt.log`）
- 前端日志：`test-results/final-acceptance-2026-12-19/frontend-test.log`
- 截图：`test-results/final-acceptance-2026-12-19/screenshots/`（18 张最终/关键截图）
- 更新但暂未应用的指南：`test-results/final-acceptance-2026-12-19/updated-guide-docs/`（6 篇 + README）与 `updated-guide-docs.patch`
- 契约文档：`docs/api-contracts.md`（已更新并与实现核对；guide 更新另行归档）
- 新增回归：`tests/python/test_final_acceptance_fixes.py`（9 项）；本轮改动文件还包括 backend/xueya/agent.py、qa_policy.py、answer_cache.py、backend/agent/answer_policy.py、frontend/js 与 CSS 若干、tests/python/test_early_review.py、test_qa_refactor_acceptance.py、docs/api-contracts.md 等（保留既有未提交改动）。
