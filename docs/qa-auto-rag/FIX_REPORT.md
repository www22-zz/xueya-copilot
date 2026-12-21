# 问题根因与修复记录（FIX_REPORT）

日期：2026-12-20

## 1. 已修复问题（真实模型测试暴露）

### FIX-1：系统指南分类器误吞课程资料/学习问题

- **现象**：真实 smoke 中「请务必依据学涯当前课程资料回答：队列遵循什么原则？」「学涯 graph 课程中 Dijkstra 小节讲了什么？」被 `system-guide` 分支拦截（`guide-not-found`，0 模型调用），完整 RAG/自动工具路径未执行；路由集 r13/r16/r33 同样命中。
- **根因**：`backend/xueya/qa_policy.py` `main_is_system_question()` 将品牌词 `"学涯"/"小涯"` 放进 `_GUIDE_FEATURE_TERMS` 与 `ui_features/platform_cue`；任何含“学涯”的学习问题只要带“什么/怎么/哪些”等词就被判为系统功能问题；同时 `plan_feature` 分支只要出现平台词就返回 True（将「学涯有哪些未完成的学习计划」也送入指南）。
- **修复**（最小范围，通用规则，无题目硬编码）：
  - 从 `ui_features` 排除 `"学涯"/"小涯"` 品牌词（仍保留 `platform_ask`/强定位词识别真实平台问题）。
  - 新增通用 `_COURSE_CONTENT_RE`（课件/教材/章节/原文/课程/定义/定理/算法/数据结构/例题/Dijkstra/graph 等）判断；课程内容问题且无明确 UI 定位/操作/平台提问时直接返回 False，不走系统指南。
  - `plan_feature` 分支不再仅凭 `platform_cue`(含“学涯”)返回 True，只接受明确 UI 定位/操作/使用问法（strong/operation/是什么/怎么用/在哪/入口/页面/功能），使「学涯有哪些未完成的学习计划」落入固定学习数据/计划路径。
- **验证**：
  - 新增 `tests/python/test_qa_auto_rag_routing.py` 回归：6 条课程/学习问题主助手与小涯分类器均 False；5 条真实平台问题仍 True。
  - 真实 smoke 复测修复后「学涯 graph 课程中 Dijkstra 小节讲了什么？」进入 `auto-tool / augmented-rag`（2 文本+1 检索+1 embedding，graph 3 条真实来源，引用正确）。
  - 离线回归 `tests/python/test_qa_refactor_acceptance.py tests/python/test_final_acceptance_fixes.py tests/python/test_qa_auto_rag.py tests/python/test_qa_auto_rag_routing.py` → **111 passed**；随后新增路由文档回归 **9 passed**。

### FIX-2：严格资料模式被“请引用原文”等普通引用请求误触发

- **现象**：真实 smoke 中「请务必依据学涯当前课程资料回答：队列遵循什么原则？请引用原文。」被 `resolve_source_policy()` 判为 `strict`，进入 strict-rag（3 次模型调用、11.2s，审查式回答），而非按需工具路径；路由集 r13「并引用原文」、r20「引用原文说明栈的后进先出」也被误判 strict。
- **根因**：`backend/xueya/qa_policy.py` `_STRICT_PATTERNS` 把任何“引用/摘录/给出…原文/出处/页码/原文是什么/第N页原文”都当作严格资料模式；而严格模式的产品语义应是“仅依据资料/不要外部知识/严格按教材原文/只看指定资料”等显式证据限定，普通“请引用原文”只是引用要求，允许正常增强/按需检索。
- **修复**（最小范围，通用规则）：
  - 移除三条过宽模式（裸 `引用|摘录...原文/出处/页码`、`原文是什么...`、`第N页原文...`）。
  - 改为带限制性限定词的引用模式：`(?:只|仅|严格|完全|纯)(?:引用|摘录|给出|提供|核对|查看|找出|定位|使用|按).{0,12}(?:原文|原话|出处|页码|第N页|教材|课本|资料|文档|课件)`；保留“只按教材/仅依据资料/不要外部知识/不要自己发挥/只根据资料”等既有严格判定。
- **验证**：
  - 新增回归断言：4 条普通资料/引用请求为 `augmented`；5 条显式严格问法（只根据资料、仅依据教材、严格按教材原文引用第3页、只按教材、只看当前课件）为 `strict`。
  - 既有严格模式测试（test_qa_refactor_acceptance、test_final_acceptance_fixes）随 111 passed 通过。

### 诊断环境问题（非产品缺陷）

- 真实评估临时库在 Windows 上出现 `sqlite3.OperationalError: unable to open database file`、Portable Corpus `CORPUS_IMPORT_FAILED`、C 编译器 `Cannot create temporary file ... Permission denied`。
- **根因**：本机系统默认 `C:\Users\...\AppData\Local\Temp` 无写权限，SQLite 临时文件/gcc 创建失败；将 `TEMP/TMP/TMPDIR` 设为工作区可写 `.tmp/real-temp` 后，Portable Knowledge/Corpus 成功导入（696 sources / 678 vectors，0 新增模型调用）并恢复正常。该修复仅在评估脚本/测试运行环境中生效，**未改产品配置**。

## 2. 真实测试发现但未在本轮修复的问题（上线阻断/待办）

### ISSUE-1（质量阻断）：检索结果与引用来源不支持结论（r20）

- **事实**：真实样本 r20「引用原文说明栈的后进先出」触发 `auto-tool`（2 文本+1 RAG+1 Embedding，源文档命中 4 条），最终展示的引用来源是 `graph(1).md` 与 `algorithm-design(1).md`（与栈无关），但正文声称引用《栈与队列知识库》SQ02，并把 `[1][2]` 指向无关来源；部分正文出现 `[平台资料正文受保护]`。
- **根因分析（待进一步确认）**：
  1. 检索层 `RagService.search` 的向量 top-k（8B 语料中 graph/algorithm 的向量命中）与 lexical（栈/队列文档为旧 2B identity，不参与 8B 向量候选）融合/截断后，前 4 条被向量或弱 lexical 结果占据；`Agent._retrieve_full` 仅在 `len(sources)<limit` 时才补充 lexical 召回，导致精确“栈/后进先出”命中未进入 tool result。
  2. 引用校验（`Q.sanitize_citations` / `finish`）只校验引用编号是否来自实际检索来源、来源版本是否有效，**不校验该来源语义上是否支持对应句子**；模型把 SQ02 内容归到 `[1][2]` 时被当作 `sources-validated` 发布。
  3. 模型对编号 `[1][2]` 的使用与来源顺序不一致（不一定总是检索排序问题，需在修复检索后再复测确认）。
- **风险**：违反“引用是否正确、真实、支持对应结论”的验收要求；在未修复前不应开启生产自动 RAG。
- **建议最小修复方向**：对 `search_course_knowledge` 的检索结果固定加入 lexical 高相关候补（不论向量是否已满 limit），或按现有 `preserve_sections`/相关性 gate 重新排序；对 marker/来源支持度增加保守校验或提示模型严格按 tool result 顺序引用；并用隔离真实样本复测 r20。未在本轮擅自改动检索核心，避免无依据调整已验收指标。

### ISSUE-2（可靠性）：并行压测时出现一次瞬时 `AI_GENERATION_FAILED`（r04）

- **事实**：r04「什么是迪杰斯特拉算法」在与其他真实基准并行时，`auto-rag` 路径 1 次模型调用后 5.1s 返回 `general-chat-unavailable`/`AI_GENERATION_FAILED`，无 token usage；同批其他请求正常。`provider` 对非 AppError 异常隐藏原因（仅 ledger meta `errorType` 可查），临时库已清理未能读取本次 `errorType`。
- **状态**：未修复/未能复现；疑似高并发下上游连接中断或瞬时 5xx/读超时。需要单独复测 r04 并在真实负载下验证 provider 错误类型诊断（不向用户泄露细节）。在未确认前不将其归因于自动 RAG 逻辑。
- **备注**：协议探测阶段单请求及顺序请求均正常。

### ISSUE-3（性能/一致性）：真实长延迟与缓存未验证

- r31 系统指南在并行测试中耗时 **46.1s**（0 模型调用，主要为 8B Embedding/系统指南检索与并发排队）；真实 Embedding 耗时单次约 7.8–15.5s，验证了“真实端点首字/总耗时远慢于 mock”的先验判断。
- 默认 `embedding_query_cache` 未启用，重复请求 `queryCacheHits=0`，暖态收益未验证；应评估开启 `XUEYA_EMBEDDING_QUERY_CACHE` / 连接复用/快照缓存的真实收益与内存。
- 某些回答中模型的“原文引用”在 `public_api_projector` 后显示为 `[平台资料正文受保护]`（受保护语料黑盒投影的既有行为），影响引用可读性；需确认该隔离语料的 platform 标记是否符合预期。
- r24 strict 无相关资料仍先召回 4 条不相关来源并调用 1 次严格模型才拒答；安全 fail-closed 正确，但检索相关性 gate 对量子纠缠类无资料问题仍过松（现有 gate 对向量命中不滤除），可优化成本。
- r11 追问（前文通用回答）模型选择检索而非直答，属合理可选但仍记一次过度检索；可观察提示词/阈值，不做单题硬编码。

## 3. 修改文件与验证范围

- 代码修改（仅 1 个文件）：`backend/xueya/qa_policy.py`（FIX-1、FIX-2）。
- 新增回归测试：`tests/python/test_qa_auto_rag_routing.py`（2 个测试函数覆盖分类器与 strict 判定）。
- 评估脚本（新增，未接入生产）：`scripts/real_api_probe.py`、`scripts/real_app_eval.py`、`scripts/real_quick_bench.py`。
- 真实评估后已运行回归：111 passed（4 个相关测试文件）+ 9 passed（routing）；**未重新运行全量 1430 项**（前一轮全量 1427 passed/3 skipped 在本轮改动前）。建议上线前再跑全量。
- 未改生产 `.env`/数据库/服务，未 commit/push/deploy。
