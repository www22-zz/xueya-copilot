# R3 408 / 考试域 UI 进展记录（task-2）

> 作用域：`frontend/js/exam408-center.js`、`frontend/css/exam408-center.css`、证据 `docs/redesign/第二轮整改/R3_证据/exam408-v2/`。
> 分支：`remediation/r1-r6-20261213`。未 commit、未切换分支、未 push。其它 Agent 的课程域文件与后端文件均未改动。
> 2026-12-13 18:31 已用交付库最新快照完成**最终视觉验收刷新**（exam408-final，53/53 检查），见 §9。

## 1. 本轮实际改动

| 文件 | 改动 |
|---|---|
| `frontend/js/exam408-center.js` | 整体重写 408/考试域 UI（约 2.1k 行）：备考中心、历年真题（年份二级）、考点专项、模拟考试、沉浸式整卷考试、考试报告、学情分析；全部走 catalog 真实 API。 |
| `frontend/css/exam408-center.css` | 新增完整 `e4-` 样式体系（沿用 stitch dark tokens）；沉浸考试时隐藏 shell 侧栏/顶栏/小伴学并全屏作答；1280/1440/1664 响应式；试卷浅色“纸张”容器；无横向溢出。 |

未改：`frontend/index.html`、`frontend/js/app.js`、`course-center.*`、`course-graph.js`、`course-star-map.css`、`backend/**`、`tests/**`、`.env`、其它 docs。`mount(el, hashParts)`/`unmount()` 契约保持不变。

### 路由

- `#space/exam408`：备考中心（四入口 + 真实进度 + 最近记录 + 索引/可作答分开口径）
- `#space/exam408/years`、`#space/exam408/years/2018`：年份列表 → 年份二级逐题索引与可用状态
- `#space/exam408/special`、`/special/<courseId>`、`/special/<courseId>/<nodeId>`：四科→章节→考点树 + 中央答题/解析
- `#space/exam408/papers`：模拟考试列表、v2 组卷、真实 409 缺口展示
- `#space/exam408/paper/<id>`：考前确认 → 沉浸整卷考试
- `#space/exam408/report/<id>`：真实考试报告
- `#space/exam408/analysis`：真实学情分析
- 旧入口 `#space/exam408/{index,special,papers,analysis}` 兼容。

### 关键实现点

- **首页**：四个明确入口（历年真题/考点专项/模拟考试/学情分析）；`真题索引 846（仅索引，可作答 0）` 与 `408 题池可作答原创题 634`、`课程题 406（本人可见）` 分开统计；四科进度来自 `/mastery`，未作答显示“未学习”；最近记录来自 `/exams`，最近待巩固来自 `/review`。
- **历年真题**：首页不铺年份；进入真题页先展示 18 年列表，点年份再展示 47 个题号/题型/分值/核验状态/来源链接，全部标注“仅索引·不可作答”；可作答真题 0，不伪造。
- **考点专项**：四科（课程）→章节→考点树（可收起，可收起筛选：题型/难度/来源/年份）；题型筛选真实生效；来源/年份/难度在数据缺失时给出“暂未接入/未标注”空态；中央答题调用 `POST /attempts`（scene=course）后显示判定、参考答案与解析；错题来自 `/review`（仅课程题可重做，408 题池错题以只读回顾呈现并说明原因）；收藏 API 未接通 → 明确空态；跳知识点使用课程中心稳定深链 `#space/learn/<courseId>/graph/<nodeId>`（与 r3-course-ui 约定）。考频：`syllabus_mappings` 为空 → “暂未接入”，不造假。
- **模拟考试**：标准卷来自 `/exams`；组卷按钮用 raw `fetch` + `X-Xueya-Token` 读取 `POST /exams` 的 409 gaps 并在页面逐槽位展示（不使用旧卷/空卷冒充）；AI 原创卷模板为空 → 明确空态。
- **沉浸考试**：`body.e4-sitting-active` 隐藏侧栏/顶栏/小伴学；固定头部 + 服务器计时（`remainingSeconds` 同步）；整卷连续滚动为主 + 可切换单题模式；右侧固定答题卡按 1–40 / 41–47 分组（数据驱动，旧卷交错题序也能正确分组）；标记题目（localStorage 按卷持久化）；修改 900ms 防抖自动保存 + 手动保存 + 保存状态/失败提示；刷新/断网按服务端剩余时间与草稿恢复；交卷确认弹窗；超时后禁用输入仅可交卷。支持长题干、多小问（`parts` 逐小问 textarea）、表格/公式/代码（复用 `XueyaRich` 安全渲染器），不泄露答案。
- **考试报告**：真实得分/客观题程序判分/综合题待评；`scoringMode` 如实映射（pending/self-assessment/timeout-settlement/ai-assisted-reference/历史旧格式）；四科分布、逐题失分（区分“未作答/答错/待评”）、你的作答 vs 参考答案/评分点、解析（`/review` 可返回时）、知识点复习入口（课程图谱深链 + 专项复练）；AI 参考评分显示“未发起”，不调用付费接口、不虚构 AI 诊断。
- **学情分析**：`/mastery` + `/review` + `/exams` 汇总；未学习/无考试/无错题均真实空态；无 AI 归因。

## 2. 真实 API 使用

全部来自隔离服务 `http://127.0.0.1:4181`（`XUEYA_DATA_DIR=.tmp/r3-exam-ui/db-v2`，拷贝自交付隔离库 `.tmp/delivery/db`，`XUEYA_CATALOG_ENABLED=1`，gate `qa-v2.0`）：

`/exam-index`、`/exam/questions`、`/exams`（GET/POST）、`/exams/{id}`、`/exams/{id}/start|answers|submit|report`、`/questions/{id}`、`/courses`、`/courses/{id}/graph|questions`、`/mastery`、`/review`、`POST /attempts`。

- 未调用 `/exams/{id}/ai-score`（付费 AI 参考评分）；报告显示“未发起”。
- `POST /exams` 的 409 gaps 使用 raw fetch + token 解析（`spaceFetch` 会丢失 409 body）；v2 题池补齐前真实触发过（见 `新版-90-历史-标准卷409真实缺口-1440x900.png`），补齐后 UI 组卷成功。
- 真实 API 调用金额：无付费模型调用，金额 0（仅本地 HTTP）。

## 3. v2 整卷最终证据（真实操作）

- 交付隔离库中已由 lead 发布 v2 综合题（published 634，gate qa-v2.0）。在**我的隔离副本**中通过 UI「生成标准模拟卷」真实调用 `POST /api/learning/space/catalog/exams` 生成 v2 卷：
  - paper id：`paper-9ff9f29bde3cf2ef7eed3b4bda98c33fa09bcf91`
  - 47 题 / 150 分 / 180 分钟 / `blueprintVersion=2`
  - 分值序列：40×2 + 41–47 = 13/10/10/13/8/7/9 = 150
  - 分节：第 1–40 题单项选择（80 分）、第 41–47 题综合应用（70 分）
- 真实操作链：开考 → 作答 12 道单选 + 2 道综合题小问 → 标记 2 题 → 自动保存“已保存” → 刷新续考（剩余 02:59:46，已答 14、标记 2、草稿保留）→ 交卷确认 → 真实报告 `score 8 / 150`、`objectiveScore 8 / 80`、`pendingPoints 70`、`scoringMode=pending`、四科分布真实。
- 报告页顶部标注：`试卷 paper-9ff9f29bde3cf2ef7eed3b4bda98c33fa09bcf91 · 47 题 / 150 分 / 180 分钟 · 蓝图 v2`；考前确认截图使用同蓝图新生成 ready 卷 `paper-e418bf22bc00bc31adac46e57da432d2bd0ed36d`（47 题/150 分/蓝图 v2）。
- 旧 legacy 10 分 standard 卷只用于开发对照，未进入最终 v2 证据；`基线-*.png` 仅作旧 UI 对照。

## 4. 截图与证据

目录：`docs/redesign/第二轮整改/R3_证据/exam408-v2/`

- `result.json`：**54 项检查（全部通过）、42 张截图清单**、v2 卷信息（含完整 paper id）、报告数据、console/pageerror、逐截图横向溢出记录、测试命令与结果。报告页与考前确认页均显式标注完整 v2 paper id、47 题 / 150 分 / 180 分钟与蓝图 v2（截图 `新版-19-*`、`新版-10-*`）。
- 三视口（1440×900 / 1664×915 / 1280×800）：408 首页、历年真题年份页、真题年份二级、考点专项树、模拟考试列表、考前确认、沉浸考试、考试报告。
- 交互/细节：专项作答前、筛选展开、作答后解析、专项空态、作答与保存状态、综合题长题、综合题作答自动保存、单题模式、刷新续考、交卷确认、报告逐题失分、报告失分明细展开（你的作答 vs 参考答案 vs 解析 + 知识点复习/专项复练入口）。
- 空态/错误态：错误态可重试、新账号真实空态（408 首页/学情分析/模拟考试/专项无题）。
- 历史对照：`基线-01..07-*.png`（旧版 UI）；`新版-90-历史-标准卷409真实缺口-1440x900.png`（v2 题池补齐前的真实 409 缺口）。

## 5. 测试与回归

| 命令 | 结果 |
|---|---|
| `node --check frontend/js/exam408-center.js` | 通过 |
| `node scripts/test.js --frontend` | **77 passed / 0 failed / 0 skipped** |
| `.venv\Scripts\python.exe .tmp/r3-exam-ui/tools/final_evidence.py` | **48/48 检查通过**；40 张截图；0 pageerror；0 横向溢出（另 1 条 console error 为错误态检查主动中断请求的预期 `net::ERR_FAILED`） |
| 补拍/复核脚本（报告 id 标注、失分明细、三视口报告） | 最终 **54/54 检查通过、42 张截图**；0 pageerror；0 横向溢出 |
| 最终 7 条 408 路由 pageerror 冒烟 | 0 pageerror / 0 console error |
| 旧路由/侧栏/主题浏览器冒烟 | `#space/exams`、`#space/practice/exam408`、`#space/review`、`#space/analysis`、`#space/learn`、`#space/materials` 均正常渲染、无 pageerror，`html[data-theme=dark]` 保持 |

## 6. 环境与安全说明

- 隔离服务端口 `4181`；数据目录 `.tmp/r3-exam-ui/db-v2`（先停旧服务后从最新 `.tmp/delivery/db` 拷贝 sqlite/wal/shm，未改交付库）。临时目录 `.tmp/r3-exam-ui/temp`。
- 为在副本中登录已配置的本地测试账号 `course-tester`，**仅在我的隔离副本**重置了该账号口令（`ExamUi2026`）；交付隔离库/正式库未修改，未输出任何密钥。
- 未 commit / 未切换分支 / 未 push；未调用付费 AI 接口，未使用假数据或空卷冒充。

## 7. 已知限制 / 未完成

1. 历年真题只有 846 条索引（题面/答案无授权），可作答真题 0；页面已明确标注，本轮未改动后端授权策略。
2. 考点专项能作答的是课程原创题；408 题池题目仅在整卷考试中作答（后端禁止单独 attempt 旁路），错题页以只读回顾呈现并说明。
3. catalog 知识点收藏 API 未接通；考频 `syllabus_mappings` 为空：均按“暂未接入”空态展示，未实现收藏/考频。
4. v2 综合题当前题干未使用 markdown 代码围栏/公式语法；渲染器已支持围栏代码、`$...$` 公式与表格，但本轮真实截图中以分段长文本/小问呈现。
5. AI 参考评分本轮未触发（付费），报告“未发起”状态已覆盖；如后续需要，需后端单独触发并标注参考性质。
6. 旧 legacy 10 分卷（含 running 实例）留在隔离副本中，仅作对照，不作为 v2 验收。

## 8. 需 lead 协调

- 最终视觉验收与集成：本任务未 commit，请 lead 统一集成/提交；如需我按新基线重新采集某张图或调整视觉密度，告知即可。
- 若要展示 v2 报告中的 AI 参考评分状态，需要额外授权真实模型调用预算；当前按“未发起”交付。
## 9. 最终视觉验收刷新（exam408-final · task-21 · 2026-12-13 18:31）

> 旧证据 exam408-v2/（54 项检查、42 张图、v2 paper paper-9ff9f29bde3cf2ef7eed3b4bda98c33fa09bcf91）**保留作历史对照、未删除**；本节用最新交付库一致性快照重跑同一套 408/考试域验收，脚本已 tracked 到 scripts/r3/final_exam_evidence.py。

### 9.1 环境与快照指纹

| 项 | 值 |
|---|---|
| 隔离服务 | http://127.0.0.1:4186 ，XUEYA_DATA_DIR=.tmp/r3-final/db-exam ，XUEYA_CATALOG_ENABLED=1 ，MIMO_API_KEY 置空（付费调用 0） |
| 数据来源 | .tmp/delivery/db/workspace.sqlite 的 SQLite backup API 一致性快照（交付库本身未修改） |
| 快照时间 / 源 mtime | capturedAt 2026-12-13T18:16:34+0800 / sourceMtime 2026-12-13T18:12:44+0800 |
| 快照 sha256 | 4bab1445a1fd3c8304fac5c79eea9d7eb86616b5e373cd3ba58fafc5c1249cdd（15626240 bytes） |
| 快照 catalog 计数 | courses 8 / knowledge_nodes 489 / questions 1931 / published 1750 / quarantined 181 / papers 21 |
| 账号 | r3exam（隔离副本注册）；空态账号 r3empty-final |
| 脚本 | scripts/r3/final_exam_evidence.py |
| 结果 | docs/redesign/第二轮整改/R3_证据/exam408-final/result.json + 41 张 PNG |
| 重跑步骤 | 1) .venv\Scripts\python.exe -X utf8 .tmp\r3-final\snapshot_db.py；2) .tmp\r3-final\serve.py start --data-dir .tmp/r3-final/db-exam --port 4186；3) 跑本脚本；4) .tmp\r3-final\serve.py stop --data-dir .tmp/r3-final/db-exam |

### 9.2 结果（脚本原始输出）

~~~
.venv\Scripts\python.exe -X utf8 scripts/r3/final_exam_evidence.py
→ {"summary": {"checks": 53, "passed": 53, "failed": 0},
   "screenshots": 41, "pageErrors": 0, "consoleErrors": 0,
   "expectedNetworkConsole": 1, "overflow": 0, "external": 0}
~~~

- **53/53 检查通过**；0 pageerror；0 非预期 console error（错误态测试主动中断 /mastery 产生的 1 条 net::ERR_FAILED 单独记入 expectedNetworkConsoleErrors）；41 张截图均为 0 横向溢出。
- 真实 v2 47 题标准卷（UI「生成标准模拟卷」按钮 → POST /api/learning/space/catalog/exams 真实生成）：
  - paper id **paper-10492285fe680b4dff9a8c74c3802f912da92132**，47 题 / 150 分 / 180 分钟 / blueprintVersion=2；
  - 分值序列 40×2 分 + 41–47 = 13/10/10/13/8/7/9（合计 150）；
  - 分节「第 1–40 题 单项选择 80 分」「第 41–47 题 综合应用 70 分」在考前确认页真实呈现；
  - 试卷快照 47 行全部含 body_snapshot（版本/分值/答案快照完整）。
- 真实操作链：开考（沉浸模式 body.e4-sitting-active、服务器计时 03:00:00）→ 作答 12 道单选 → 自动保存「已保存 18:32:16」→ 已答 12 → 标记 2 题 → 综合题 41/42 小问作答（3 个 textarea）→ 自动保存 → 单题模式 → 刷新续考（剩余 02:59:46、已答 14、标记 2、草稿保留）→ 交卷确认（“已答 14 / 47 题”“综合题待评”）→ 报告。
- 真实报告（API 与页面一致）：score **4 / 150**，objectiveScore **4 / 80**（程序判分），subjectiveScore 0，pendingPoints **70**，scoringMode=pending，四科分布 数据结构 2/45、计算机组成原理 2/45、操作系统 0/35、计算机网络 0/25（各科 pending 数与分值真实）；报告页标注 paper id · 47 题 / 150 分 / 180 分钟 · 蓝图 v2；AI 参考评分显示“未发起”，逐题失分 45 题需复核。
- 三视口 1440×900 / 1664×915 / 1280×800 覆盖：408 首页、历年真题年份、真题年份二级、考点专项树、模拟考试列表、考前确认、沉浸整卷、考试报告；另含专项作答前/筛选展开/作答解析/筛选空态/专项多选、作答与保存、综合题长题、综合题自动保存、单题模式、刷新续考、交卷确认、报告逐题失分、错误态可重试、新账号真实空态（首页/学情/模拟考试/专项）。

### 9.3 与旧版 exam408-v2 证据的差异

| 项 | exam408-v2（旧，保留） | exam408-final（本轮） |
|---|---|---|
| 快照 | 早期交付库（v2 题池刚补齐，published 634） | 18:16 快照（published 1750 / quarantined 181 / 8 门课程） |
| 真题索引 | 846 个题号 / 18 年 | 846 个题号 / 18 年（未变） |
| 408 可作答计数 | 634（旧口径） | **1152**（/exam/questions 口径：exam408 375 + 4 门 408 课程题 777） |
| v2 paper | paper-9ff9f29b…（47/150/180） | paper-10492285fe…（47/150/180，蓝图 v2，分值序列一致） |
| 报告 | score 8 / 150，objective 8 / 80 | score 4 / 150，objective 4 / 80（随机作答不同属正常） |
| 检查 / 截图 | 54 / 42 | **53 / 41**（空态文案与筛选空态改为真实可复现路径） |
| 专项空态 | 固定无题考点 ds-c01-n4 | 当前所有叶节点均有题；改为「考点存在但无多选」的真实筛选空态 ds-c01-n1 |
| 脚本 | .tmp/r3-exam-ui/tools/final_evidence.py（临时） | scripts/r3/final_exam_evidence.py（tracked、参数化） |

### 9.4 本轮发现的问题（不改 frontend，交 lead 决定是否派修）

1. **408 首页「考点专项练习」卡片口径混用（真实 UI 缺陷，影响“4 门课程”说法）**：卡片 meta 渲染为「4 门课程 · 417 个考点 · 1375 道课程题」，其中 417/1375 来自 /mastery 的全部 8 门可见课程（含 ML/DL/AI Agent/数据库），与“4 门课程”文案不一致。
   - 证据：新版-01-408首页-1440x900.png；代码定位 frontend/js/exam408-center.js renderHome：nodeCount += (course.nodes||[]).length、courseCount += course.questionCount 遍历 (mastery.courses||[])（全部 8 门），而前缀写死 SUBJECTS.length + ' 门课程 · '。
   - 建议修复（下轮，不在本卡写作用域）：mastery.courses.filter(c => SUBJECTS.some(s => s.id === c.courseId)) 后再求和，或把文案改成“全部课程”。
2. v2 试卷 status 字段：脚本在“生成后立即”读取为 ready（交卷后由 report.status=submitted 记录；同一 result.json 的 report 段为 submitted），不是缺陷，重跑/复核时可对照 report 段。
3. 408 可作答计数 1152 是 /exam/questions 的聚合口径（含 4 门 408 课程题），不是 exam408 独立题池 375；页面“408 题池 · 已发布并通过审核”说明与后端口径一致，但阅读者容易误认为 1152 全是 exam408 真题池题。建议在文档/页面注明口径（不改后端）。

### 9.5 未完成 / 已知限制（最终版）

1. 历年真题只有 846 条索引（题面/答案无授权），可作答真题 0；页面已明确标注。
2. 考点专项能作答的是课程原创题；408 题池题目仅在整卷考试中作答（后端禁止单独 attempt 旁路）。
3. catalog 知识点收藏 API 未接通；考频 syllabus_mappings 为空：均按“暂未接入/未接通”空态展示。
4. AI 参考评分未触发（付费；本轮服务空 key、预算 0），报告“未发起/综合题待评”。
5. 交付库仍在被其他 Agent 写入（r1-course-quarantine 修复课程隔离题）；本节证据对应 18:16 快照，**最终冻结快照后需按 lead 通知重跑**（脚本已参数化，约 3–5 分钟），预期 published/quarantined 小幅变化、章节结构与 408 题池不受影响。
6. 旧 legacy 10 分卷与旧版基线截图仅作历史对照，不作为本轮最终验收。
