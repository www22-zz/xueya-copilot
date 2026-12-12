# 证据 03 · API 路由、前端页面与组件地图

采集方式：以临时 `XUEYA_DATA_DIR` 创建 FastAPI app（不启动服务、不访问生产库），递归枚举 `app.routes`；前端路由/函数以只读 grep + 文档 `docs/guide/02-页面与路由目录.md` 交叉核对。

## 1. 后端路由总览（98 条记录，含兼容 catch-all）

### 1.1 平台与账号（`backend/xueya/app.py`、`account.py`）
- `GET /api/health`；`POST /api/account/{setup,register,login,logout,password}`；`GET /api/account/status`
- `POST /api/platform/shutdown`（需 stopToken）
- 平台通用：`GET /api/platform/bootstrap`、`/workspace`（GET/PUT）、`/courses`、`/documents`（GET/upload/original/update/remove/import-original）、`/jobs`（GET/POST/status/cancel/retry/events）、`/tools`、`/tools/call`、`/actions/{confirm,cancel}`、`/entities`、`/audit`、`/invocations`、`/migration/{preview,apply,backup}`
- RAG/知识库/资料库/工作台：`/api/platform/rag/{operation}`、`/knowledge/{operation}`、`/library/{operation}`、`/workbench/{operation}`（operation 由各 install_* 注册）

### 1.2 练习（`backend/xueya/practice_api.py`，前缀 `/api/practice`）
- `GET /bank?source=workspace`、`GET /bank?courseId=…`
- `GET /state`、`POST /ops`、`GET /notes/{questionId}`
- `POST /generation/{setId}/{resume,cancel}`（旧 100+100 兼容引擎，默认关闭）
- `GET/POST /analysis`、`/analysis/sources`、`/analysis/schedule`、`/analysis/candidates/{id}/submit`、`/analysis/reports/{id}`、`/analysis/reports/{id}/chat`、`/analysis/jobs/{id}`

### 1.3 学习空间（`backend/xueya/study_space_api.py`，前缀 `/api/learning/space`）
- 考试：`GET/POST /exams`、`GET /exams/{id}`、`POST /exams/{id}/{start|answers|submit}`
- 资料/图谱：`GET /materials`、`GET /course-graph`、`POST /course-graph/continue`、`GET /materials/concept/{conceptId}`、`POST /materials/prepare`、`POST /materials/supplement`、`GET/POST /attendance`、`GET/POST /favorites`
- 视频课程：`GET /courses`、`POST /courses/{save,progress,delete}`
- 计划/框架：`GET /plan/{active,list,{id},connectivity}`、`POST /plan/{generate,draft,adopt,adjust-preview}`、`POST /plan/{id}/{route,practice}`、`POST /plan/task/{toggle,delay,link}`、`POST /plan/sync-course`、`GET /today`
- 框架：`GET /framework/list`、`GET /framework/{id}`、`POST /framework/{generate,jobs,patch}`、`DELETE /framework/{id}`
- 小测/评阅：`POST /quiz/{fixed-attempt,generate,grade,attempts,jobs}`、`GET /quiz/{list,question/{id},attempts/{id}}`、`POST /quiz/attempts/{id}/{review|correct}`
- 作业：`GET /jobs/{id}`、`POST /jobs/{id}/cancel`
- 陪学/演示：`GET/POST /companion/{guide,chat}`、`GET /algorithm-demo/{questionId}`

### 1.4 旧学习域兼容层（`backend/xueya/learning_integration.py`）
- `ANY /api/learning/{path}` catch-all（answers、questions/generate、quiz/preview、study/session、plan/*、diagnosis/*、card/*、reviews/*、chapter、runs/* 等）。当前新 UI 主要使用 `/api/learning/space/*`，旧层作为兼容实现保留，是阶段 01 需要识别并隔离的第二套学习 API。

### 1.5 AI 与解析
- `POST /api/{ai|ai/stream|agent|agent/stream|topics|questions|suggestions|agent/suggestions}`、`POST /api/parse?type=pdf|docx`、`POST /api/tts`
- 前端调用：`/api/learning/space/workbench/code/{capabilities|run|analyze}`（判题/AI 复杂度）

## 2. 前端页面与路由（hash 路由；`frontend/js/app.js` route()）

| 路由 | 视图标题 | 渲染文件 | 侧栏入口 | 备注 |
|---|---|---|---|---|
| `#home` | 产品首页 | `frontend/index.html` + `home-motion.js` | — | 公开首页，滚动/动效 |
| `#space/overview` | 工作台概览 | `overview-view.js` | 顶部「学习中心」 | 登录门禁首选页 |
| `#space/ask` | AI 助手 | `ui/workspace-views.js` chat | 顶部「AI 伴学助手」 | SSE 流式、引用、历史 |
| `#space/materials[/corpus|/video|/plan|/{docId}/{conceptId}]` | 课程资料学习 | `material-learning.js` + `course-graph.js` + `plan-workbench.js` + `courses-workspace.js` | 「课程资料学习」 | 当前课程书架/星轨/计划入口 |
| `#space/courses[/{courseId}/{episodeId}]` | 课程学习 | `courses-workspace.js` | 概览卡片（无侧栏） | 视频课程目录/播放 |
| `#space/practice[/hot100|/exam408|/foundation|/interview|/legacy|/ai|/ai/{qid}/{attemptId}]` | 练习 | `practice-hub.js` + `practice-view.js` + `study-quiz.js` | 「算法学习」→/hot100 | 题库列表/答题/代码运行/错题 |
| `#space/review[/materials|/algorithms|/exams]` | 错题本 | `practice-view.js` mountReview | 「错题本」 | 三类错题 |
| `#space/exams[/{examId}]` | 408 考研学习 | `exam-workspace.js` | 「408考研学习」 | 工作台+答卷 |
| `#space/knowledge` | 个人资料库 | `knowledge-base.js` | 「个人资料库」 | 上传/解析/确认/索引/OCR/删除 |
| `#space/analysis[/plans]` | AI 学习分析 | `analysis-view.js` + `plan-view.js` | 概览/今日学习 | 报告、我的计划 |
| `#space/frameworks[/{id}]` | 知识框架历史 | `framework-view.js` | 无侧栏（链接） | 概念框架 |
| `#space/media` | 录音与视频工具 | `media-workspace.js` | 无侧栏 | 媒体/转写 |
| `/algorithm-demo.html?question=…` | 算法交互演示 | `algorithm-demo.html` + `algorithm-lab.js` | 题目详情入口 | 不执行用户代码 |
| `#space/algorithms`→`#space/practice/hot100`；`#space/library`→`#space/knowledge` | 重定向 | `app.js` route() | — | 旧链接兼容 |

## 3. 前端可复用组件（按职责）

| 组件/文件 | 现有职责 | 可复用点 | 需改造点 |
|---|---|---|---|
| `frontend/js/course-graph.js` | 书架、知识星轨（4 列逐层展开）、缩放/拖动/搜索、知识点弹窗、收藏、覆盖率面板 | 星轨视觉与交互、书架卡片、节点弹窗、收藏 | 增加课程主页四内页、掌握状态、408 范围筛选、L1/L2/L3、前置知识、资料原文定位 |
| `frontend/js/material-learning.js` | 资料学习工作台、标签页、签到、轮询、返回位置 | 页面骨架与轮询/缓存机制 | 作为“课程学习中心”骨架，改四内页与课程上下文 |
| `frontend/js/concept-practice.js` | 知识点练习（难度分组、来源版本/页码、补题确认） | 精确跳题与补题交互 | 并入课程练习右栏/章节树 |
| `frontend/js/study-quiz.js` | 小测题卡、作答保存、AI 参考评阅、复核/修正 | 题型卡与评阅链 | 接入统一 attempt 模型 |
| `frontend/js/practice-view.js` | 题库列表/筛选、单选/多选/判断/填空/简答/代码、题解、笔记、错题、408 综合小问自评、代码运行 | 题型渲染器、错题、自评、代码台 | 课程练习与 408 专项复用同一渲染器，增加导航模式区分 |
| `frontend/js/exam-workspace.js` | 408 工作台、组卷弹窗、单题视图、答题卡、服务端倒计时、逐题保存、交卷、报告 | 考试壳/计时/保存/评分报告 | 47 题/150 分/180 分蓝图、整卷视图、标记、主观题、待评、AI 禁令 |
| `frontend/js/knowledge-base.js` | 上传、解析、修订确认、向量索引、OCR、删除、原件下载 | 课程资料管理能力 | 平台/个人切换、节点关联、出处定位、解除关联 |
| `frontend/js/analysis-view.js` / `plan-workbench.js` / `plan-view.js` / `learning-route.js` | 学情分析、计划生成/采用/路线 | 保留并统一数据关联 | 与课程/408 场景统计解耦、真实掌握度证据 |
| `frontend/js/ui/rich-content.js` | Markdown 子集 + MathML 公式渲染（自研 escape，无第三方 sanitizer） | 长题干/公式/代码渲染 | 净化与可访问性补强 |
| `frontend/js/services/practice-client.js` + `state/practice-store.js` | 题库缓存、离线 op 队列、幂等同步 | 复用离线/同步机制 | 适配新题库分类与场景 |
| `frontend/css/stitch-theme.css` | 141 个 design token（浅/深色） | 视觉基线 | 不得全局改色，只局部扩展 |
