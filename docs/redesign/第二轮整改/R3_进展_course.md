# R3 课程域 UI 重构 · 进展记录（r3-course-ui / task-1）

> 范围：课程书架、课程主页、知识星轨、知识点详情弹窗、章节练习、课程资料。
> 408/考试/报告由 r3-exam-ui 负责，不在本记录内。
> 状态：实现与自动化验收完成；2026-12-13 18:26 已用交付库最新快照（8 门课程）完成**最终视觉验收刷新**（见 §11）；未 commit，由 lead 集成。

## 1. 改动文件（严格在写作用域内）

| 文件 | 类型 | 说明 |
|---|---|---|
| `frontend/js/course-center.js` | 重写 | 书架/课程主页/三栏练习/资料/宽详情弹窗/空错态；挂载契约不变 `window.XueyaCourseCenter.mount(el, parts)` / `unmount()` |
| `frontend/css/course-center.css` | 重写 | 新样式统一 `ccv-` 前缀；保留旧 `cc-` 兼容块（并行整改期 exam408-center.js 仍引用，见 §9） |
| `frontend/js/course-star-map-v2.js` | 新增 | 知识星轨画布（逐层展开/曲线轨道/搜索/缩放/拖动/适应画布/掌握状态/考纲空态/键盘） |
| `frontend/css/course-star-map-v2.css` | 新增 | 星轨样式，`csm2-` 命名空间；由 course-center.js 动态注入 |

未修改：`frontend/index.html`、`frontend/js/app.js`、`frontend/js/course-graph.js`、`frontend/css/course-star-map.css`、`frontend/js/exam408-center.js`、`frontend/css/exam408-center.css`、`backend/**`、`tests/**`、`.env`、其他 docs。新增样式/脚本按要求由 course-center.js 动态注入，index.html 零改动。

## 2. 路由与挂载契约（保持向后兼容）

- `#space/learn` → 课程书架
- `#space/learn/<courseId>`（或 `/overview`）→ 课程主页·概览
- `#space/learn/<courseId>/graph` → 知识图谱（知识星轨）
- `#space/learn/<courseId>/graph/<nodeId>` → 星轨自动展开定位并打开宽详情弹窗
- `#space/learn/<courseId>/practice` → 三栏章节练习
- `#space/learn/<courseId>/practice/<nodeId>` → 按知识点过滤
- `#space/learn/<courseId>/practice/<nodeId>/<questionId>` → 精确打开题目
- `#space/learn/<courseId>/materials` → 课程资料
- `#space/learn/<courseId>/progress` → 旧“学情与错题”路由仍可访问，渲染概览并在页脚提示“学情已并入概览”
- 挂载：`mount(el, location.hash.split('/'))`，parts[2]=courseId、parts[3]=tab、parts[4..5]=深链；内部切换用 `history.replaceState` + 局部重渲染，跨页进入书架/课程走 `location.hash`。

## 3. 真实 API 与数据驱动

全部来自真实 catalog 接口（隔离服务 / 隔离 DB），页面代码没有硬编码章节数、知识点数或节点 ID：

- `GET /api/learning/space/catalog/courses`：书架课程、kind/visibility/status/version
- `GET /api/learning/space/catalog/courses/{id}/graph`：章节+知识点树、父子关系
- `GET /api/learning/space/catalog/courses/{id}/progress`：questionCount/attempted/mastered/latest
- `GET /api/learning/space/catalog/mastery`：按课程/节点的真实掌握统计（分数以最近一次作答为准）
- `GET /api/learning/space/catalog/courses/{id}/questions`：课程题列表（按 nodeId 过滤）
- `GET /api/learning/space/catalog/questions/{id}`：题目正文/选项/小问（不含答案）
- `GET /api/learning/space/catalog/nodes/{id}`：知识点正文 content_l1/l2、goals_json、relations、resources
- `GET /api/learning/space/catalog/sources/{id}`：来源标题/出版方/许可
- `POST /api/learning/space/catalog/attempts`：提交作答（真实写库、确定性判分、幂等）
- `GET /api/learning/space/catalog/courses/{id}/programming`：课程编程实践（reference_only_offline）

说明：
- 章节数/知识点数、进度、待巩固、正确率、题目数、每题作答状态均由接口计算；R4 后 OS/CN 变为 10 章、节点 ID 迁移无需改前端。
- “已发布 vX”/“未发布”来自 `course.status` 与 `course.version`；未发布平台课程不会渲染为可点击卡片。
- 掌握状态只用真实作答：未作答=未学习，无配题=暂无配题，最近一次均满分=已掌握，曾错/未满分=待巩固。
- 学习位置（继续学习条）只记录本机浏览到的章节/知识点（localStorage），并配真实服务端进度数字，不预填。

## 4. 页面实现要点

### 课程书架
纵向书籍封面 + 书脊 + 学科线稿（4 门课各自线稿），封面宽 176–220px、`aspect-ratio:5/7≈1.4`，3–5 列自适应；上方继续学习条（真实上次位置 + 真实进度）、分类 chips、课程搜索；下方课程名、平台/个人、章节数·知识点数、真实进度条；个人课程与平台课程分组保留；不可读课程显示禁用态而不是空壳。

### 课程主页
书封+标题+简介+继续学习；4 个 tab：课程概览/知识图谱/章节练习/课程资料；概览含 4 个真实统计（进度、已掌握知识点、待巩固、练习正确率）、继续学习建议（基于未掌握知识点）、待巩固清单、纵向章节清单（可展开，知识点为文本链接而非卡片）；学情并入概览，旧 `/progress` 路由提示已合并。

### 知识星轨（course-star-map-v2）
- 主画布占满内容宽度（`calc(100vh - 392px)`，450–700px 高），深色星空画布在 light/dark 主题下都可读。
- 初始只渲染课程根节点 + 一级章（10 章两列交错 + 章节序号，桌面实测可读、无横向溢出）；点击章节逐层展开下一级，一次展开一个分支，节点位置固定、仅增量插入并淡入，已有节点/画布状态不跳变。
- 轨道曲线：根节点→竖向主干→章节分轨；展开章节→知识点曲线；激活轨道高亮 + 虚线流动动效。
- 滚轮以指针为中心缩放、空白拖动平移、＋/－/适应画布。
- 搜索：输入即列出匹配章节/知识点（含路径与状态），↑/↓ 选择、Enter 定位（叶节点直接打开详情），无匹配显示空态。
- 掌握状态按钮单独切换（关闭后不显示掌握文字，只保留题量）；考纲范围按钮单独切换，因 `syllabus_mappings` 为空，开启时显示明确空态说明，不伪造考纲标记。
- 键盘：节点 `role=button` + `tabindex=0`，Enter/Space 展开或打开；Esc 关闭详情并把焦点还给原节点；状态不只靠颜色（同时有图标 + 文字）。

### 知识点详情（宽弹窗）
`min(880px, 100vw-44px)`（760–920 区间，小屏自适应），遮罩不挤压主画布，正文独立滚动；tab：快速理解（content_l1 + 学习目标 + 前置/后续知识 + 掌握状态）、深入学习（content_l2，公式 MathML、代码块、列表、表格）、练习实战（本节点真实配题列表，点题直达练习）、参考资料（真实 sources 标题/出版方/许可/外链，空态明确）；底部“开始针对性练习 →”精确定位到该知识点首题；关闭/Esc 回到原图谱节点。收藏按钮显示“收藏未接通”（接口缺失，不伪造）。

### 章节练习（三栏）
左章节树 210px（可折叠，章节→知识点两级，显示题量与已答进度）；中央 ≥600px（宽屏实测 658–874px）题目区；右辅助栏 240px（可收起，≤1359px 以抽屉展开并有收起按钮）。题干/选项清晰，题号/题型/难度/知识点可见（difficulty 为空时如实“难度未标注”）；未提交不出现答案/解析，提交后展示判定、你的答案、正确答案、解析与真实入库提示；支持单选/多选/填空/简答/代码渲染与提交（后三者保存待复核，不自动判分）；上一题/下一题/返回列表；右侧“本题知识点/掌握状态/来源与资料回跳”走真实接口；AI 提示按钮明确说明需外部付费模型、本轮未启用，不生成假提示。

### 课程资料
从章节知识点 `/nodes/{id}` 聚合真实 resources → `/sources/{id}` 展示来源与许可；编程实践读取 `/courses/{id}/programming`；个人资料库/旧资料页兼容入口。

## 5. 空态 / 错误态 / 主题

- 真实空态：无配题知识点（`ds-c01-n4`）→“该范围内暂无已发布题目”；考纲范围未接入；课程资料/编程实践为空；搜索无匹配。
- 错误态：课程不存在（真实 404）显示错误说明+重试；书架请求失败（Playwright 拦截模拟，仅验证 UI）显示错误+重试，重试可恢复。
- light/dark 主题均用 stitch-theme token；星轨画布保持深色星空但文字对比度与主题无关；两套主题均已截图。

## 6. 测试与结果

### 浏览器验收（第一版：真实 Edge + Playwright，隔离服务 127.0.0.1:4183 + 隔离 DB 副本，旧 4 课程数据）
脚本：`.tmp/r3-course-ui/accept.py`（临时目录，不提交；已被 §11 的最终脚本取代为准）。
```
.venv\Scripts\python.exe .tmp/r3-course-ui/accept.py
→ {"summary": {"total": 83, "passed": 83, "failed": 0},
   "screenshots": 41, "pageErrors": 0, "consoleErrors": 0,
   "expectedNetworkConsole": 3, "external": 0}
```
- 83 项检查全部通过，覆盖：书架/搜索/分类、课程主页统计与章节、星轨初始/展开/切换分支/缩放/适应/滚轮、掌握状态与考纲空态、搜索定位、详情弹窗宽度/公式代码/参考资料/练习实战、Enter/Esc 键盘与焦点归还、深链定位、三栏尺寸（左 200–230/中≥600/右 220–260）、作答前不显示答案、提交后显示解析、多选、长题干、辅助栏与章节树收起、1280 默认折叠 + 抽屉、资料页、空态、错误态与重试、继续学习条、浅色主题、旧路由与侧栏/小涯回归。
- 0 pageerror、0 非预期 console error；错误态测试产生的 404/ERR_FAILED 网络 console 单独记录在 `expectedNetworkConsoleErrors`。
- 每个截图都测量 `document.scrollWidth-clientWidth`，横向溢出为 0。

### 前端回归
```
node scripts/test.js --frontend
→ ℹ tests 77  ℹ pass 77  ℹ fail 0
```

### 证据（第一版基线，保留作历史对照）
`docs/redesign/第二轮整改/R3_证据/course-v2/`（41 张 PNG + `result.json`）：
- 书架 1440/1664/1280、搜索、继续学习条、浅色主题
- 课程主页概览 1440/1664/1280、1440 全页、知识点弹窗
- 星轨初始 1440/1280、一级展开 1440/1664、二级展开（切换分支）、搜索定位、考纲空态、详情弹窗（快速理解/深入学习/参考资料/练习实战）1440/1664/1280、深链定位
- 练习作答前/提交后解析/多选作答前/多选提交后/长题干/1440/1664/1280/辅助栏收起/章节树折叠/辅助栏抽屉
- 课程资料、空态-知识点暂无配题、错误态-课程不存在、错误态-书架读取失败

## 7. 已知后端/数据问题与绕行（backend 未改）

| 问题 | 绕行 |
|---|---|
| `GET /nodes/{id}` 的 questions 因 SQL 未 SELECT visibility 恒空 | 详情弹窗练习列表改用 `/courses/{id}/questions` 按 nodeId 过滤；node() 的 node/relations/resources 照常使用 |
| catalog 节点无收藏 API | 弹窗收藏按钮禁用并标注“收藏未接通”，不伪造 |
| `syllabus_mappings` 为空 → 考纲范围/考频无真实数据 | 考纲开关只显示明确空态说明 |
| 课程题 difficulty/topic 为空 | 如实显示“难度未标注”，不编造 |
| 当前交付库中课程图只有根→章→知识点两层 | 展开逻辑按 parent_id 递归支持任意深度；本数据集无第 3 层可截图（已知限制写入 result.json） |
| 课程题已发布数据只有单选/多选 | 填空/判断/简答/综合/代码均有渲染与提交路径；本数据集无真实样本可截图（已记录限制，未用假数据） |
| `spaceFetch` 丢失非 2xx body | 本模块用到的 POST/GET 错误仅需 message；无 409 body 依赖 |

## 8. 未完成 / 阻塞

- 无阻塞项。
- 待 lead 集成：三个前端文件（2 改 2 增）与证据/本记录一起 review；不需要改 index.html。
- R4 数据更新（OS/CN 10 章、节点 ID 迁移）后建议复跑一次浏览器验收脚本，确认所有数字随接口变化；代码无硬编码章节数/节点 ID。
- 未 commit（按要求）。

## 9. 并行整改协调

- 408/考试域由 r3-exam-ui 负责，本记录未改其文件；深链契约已与其对齐（`#space/learn/<courseId>/graph/<nodeId>` 等，见 §2）。
- `course-center.css` 末尾保留旧 `cc-*` 通用类最小兼容块：整改期间 `exam408-center.js` 曾复用这些类名；若考试域确认已完全改用自有类，可在集成时删除该兼容块以精简样式。
- 与 lead 的约定：全部数据驱动；截图中的章节数/题量随隔离 DB 快照变化属正常（本轮为交付库 12-13 快照；R4 更新后自动变化）。

## 10. 开发中修复的关键问题（自查记录）

1. **app 双次 mount 竞态**：页面初始化时 `mount()` 会被调用两次，第一次的题库请求 token 失效后 `questionsLoading` 永久为 true，导致三栏练习一直“正在读取课程题目…”。修复：`mount()` 时整体重置本轮状态并销毁旧星轨实例，题库请求带 token 校验。
2. **星轨展开后知识点出画布**：初始视图只框住“根+章节”，首次展开的知识点落在视口外；且叶子栈在靠近顶部/底部章节时 y 为负、无法点击。修复：叶子布局上下夹取，展开后若可见节点超出当前 viewBox 自动 fit。
3. **星轨布局占宽不足**：单列章节使内容呈竖长条、文本被缩得偏小；改为两列交错章节 + 竖向主干 + 分轨，1440 下画布内容接近铺满，标题 15.5px/标签 12.5px 在 SVG 缩放后仍 ≥12px 可读。
4. **详情弹窗暗色公式/代码块白底白字**：全局 `.rich-content` 的代码块/公式块背景为浅色，暗色主题下不可读；在 `ccv-rich` 内按主题 token 重新着色（含 light/dark）。
5. **1280 抽屉遮挡工具栏**：右辅助栏在窄屏以抽屉展开后覆盖“辅助栏”按钮；在抽屉内加“收起”按钮，键盘/点击均可关闭。
6. **并行样式冲突**：新课程中心样式统一 `ccv-` 前缀避免与 408 域冲突，并在 CSS 末尾保留旧 `cc-` 最小兼容块。
## 11. 最终视觉验收刷新（course-final · task-21 · 2026-12-13 18:26）

> 前序证据 「R3_证据/course-v2/」 基于旧 4 课程数据（DS 60 叶 / 122 题）。交付库在 R4 后已扩到 8 门课程，本节用**最新交付库一致性快照**重跑同一套浏览器验收并补齐新课程覆盖，旧目录**保留作历史对照、未删除**。

### 11.1 环境与快照指纹（可复核）

| 项 | 值 |
|---|---|
| 分支 | remediation/r1-r6-20261213（未 commit / 未切分支 / 未 push） |
| 隔离服务 | http://127.0.0.1:4185 ，XUEYA_DATA_DIR=.tmp/r3-final/db ，XUEYA_CATALOG_ENABLED=1 ，MIMO_API_KEY 置空（付费调用 0） |
| 数据来源 | .tmp/delivery/db/workspace.sqlite 的 **SQLite backup API 一致性快照**（交付库本身未修改） |
| 快照时间 / 源 mtime | capturedAt 2026-12-13T18:16:34+0800 / sourceMtime 2026-12-13T18:12:44+0800 |
| 快照 sha256 | 4bab1445a1fd3c8304fac5c79eea9d7eb86616b5e373cd3ba58fafc5c1249cdd（15626240 bytes） |
| 快照 catalog 计数 | courses 8（public+published）/ knowledge_nodes 489 / questions 1931 / published 1750 / quarantined 181 / papers 21 |
| 账号 | r3final（仅在隔离副本注册；独立于交付库已有账号） |
| 脚本 | scripts/r3/final_course_evidence.py（tracked、参数化复用；检查项全部来自真实接口，不写死课程数/章节数） |
| 结果 | docs/redesign/第二轮整改/R3_证据/course-final/result.json + 52 张 PNG |
| 重跑步骤 | 1) .venv\Scripts\python.exe -X utf8 .tmp\r3-final\snapshot_db.py（一致性快照+指纹）；2) .tmp\r3-final\serve.py start --data-dir .tmp/r3-final/db --port 4185；3) 跑本脚本；4) .tmp\r3-final\serve.py stop --data-dir .tmp/r3-final/db |

### 11.2 快照内课程数字（接口事实，页面逐项核对）

| 课程 | 章节 | 知识点（叶） | 课程题 | 书架卡片数字核对 |
|---|---|---|---|---|
| 数据结构 DS | 10 | 64 | 212 | 通过 10 章 · 64 个知识点 |
| 计算机组成原理 CO | 7 | 46 | 149 | 通过 7 章 · 46 个知识点 |
| 操作系统 OS | 10 | 55 | 211 | 通过 10 章 · 55 个知识点 |
| 计算机网络 CN | 10 | 52 | 205 | 通过 10 章 · 52 个知识点 |
| 机器学习 ML | 10 | 49 | 155 | 通过 10 章 · 49 个知识点 |
| 深度学习 DL | 10 | 49 | 147 | 通过 10 章 · 49 个知识点 |
| AI Agent | 9 | 48 | 146 | 通过 9 章 · 48 个知识点 |
| 数据库 DB | 10 | 50 | 150 | 通过 10 章 · 50 个知识点 |

8 张书架卡片全部渲染，数字与 /courses/{id}/graph、/courses/{id}/progress 接口一致；408 题池 375 道（published 合计 1750 = 1375 课程题 + 375 题池）。

### 11.3 结果（脚本原始输出）

~~~
.venv\Scripts\python.exe -X utf8 scripts/r3/final_course_evidence.py
→ {"summary": {"total": 102, "passed": 102, "failed": 0},
   "screenshots": 52, "pageErrors": 0, "consoleErrors": 0,
   "expectedNetworkConsole": 3, "external": 0,
   "facts": {"courses": 8, "dsQuestions": 212}}
~~~

- **102/102 检查通过**（旧版 83 项，新增 19 项：8 门书架 / 5 门必需课程 / 8 张卡片数字对照 / OS·CN·ML 课程页 10 章与星轨展开 / 搜索无匹配空态 / 继续学习条动态断言 / 数据完整性等）。0 pageerror、0 非预期 console error（错误态测试的 3 条网络 404/ERR_FAILED 单独记入 expectedNetworkConsoleErrors）、0 外网请求、52 张截图全部 scrollWidth-clientWidth<=1（无横向溢出）。
- 三视口 1440×900 / 1664×915 / 1280×800；另含 light 主题截图。
- 真实交互覆盖：书架搜索/分类/继续学习、DS+OS+CN+ML 课程主页章节清单、知识星轨初始/一级展开/切换分支/缩放/适应/滚轮/掌握开关/考纲空态/搜索定位/搜索无匹配、详情弹窗 4 个 tab、Enter/Esc 键盘与焦点归还、深链定位、三栏练习（作答前不泄答案→提交后真实判分+解析）、多选与长题干、辅助栏/章节树收起、1280 抽屉、课程资料、课程不存在/书架读取失败错误态与重试、旧路由与侧栏/小涯回归。

### 11.4 与第一版（course-v2）证据的差异

| 项 | course-v2（旧，保留为历史对照） | course-final（本节，最终） |
|---|---|---|
| 数据 | 交付库 12-13 早期快照，4 门课程 | 18:16 快照，**8 门**课程（含 ML/DL/AI Agent/数据库） |
| DS 知识点 / 题数 | 60 叶 / 122 题 | **64 叶 / 212 题** |
| 课程页覆盖 | 仅 DS | DS + **OS/CN/ML** 各 10 章页与星轨展开 |
| 空态 | 「知识点暂无配题」真实空态（ds-c01-n4） | 该空态**已不可复现**（8 门课程 489 节点全部叶节点有题，接口核对 0 缺口）；改为“数据完整性 0 缺口”检查 + 书架/星轨搜索无匹配空态截图 |
| 检查 / 截图 | 83 / 41 | **102 / 52** |
| 脚本 | .tmp/r3-course-ui/accept.py（临时） | scripts/r3/final_course_evidence.py（tracked、参数化） |

### 11.5 未完成 / 已知限制（最终版）

1. catalog **知识点收藏 / 考频 / 考纲范围** 接口仍未接通：详情弹窗显示“收藏未接通”，星轨考纲范围显示“未接入”空态，未伪造数据。
2. 课程题 difficulty/topic 在交付库中为空：练习页如实显示“难度未标注”。
3. 课程图只有“根→章→知识点”两层；逐层展开支持更深层级，但当前数据无第 3 层可截图。
4. 旧「知识点暂无配题」空态在当前数据下不可复现（所有叶节点已有题）；如后续再出现无题叶节点，脚本会自动回到真实空态截图路径。
5. AI 伴学/提示/评分需外部付费模型：本轮服务以空 key 启动、预算 0，未触发；UI 明确提示“未启用自动调用，也不会伪造提示内容”。
6. 交付库仍在被其他 Agent 写入（r1-course-quarantine 修复隔离题等）。本节证据对应 18:16 快照；**最终冻结快照确定后需按 lead 通知重跑**（脚本已参数化，预计 5–8 分钟），届时 published/quarantined 与个别课程题数可能小幅变化（章节结构不变）。
7. 旧错题本入口变化：侧栏「错题本」#space/review 已由 R6 统一错题/掌握闭环 UI（practice-view.js）接管；课程域概览仍显示来自 /mastery 的“待巩固知识”，两者都基于真实作答，但课程页内不再内嵌旧错题列表（R6 记录 §10.4 的既定 fallback）。
