# 星途（Xingtu）

> **面向计算机专业与 408 考研/算法备考的本地隐私优先 AI 伴学工作台**  
> （项目内部包名与兼容标识保留为 `xueya-copilot` / `backend/xueya/`）

**星途**将课程知识库、有据 AI 问答、8 门 CS 核心课 3D 书架与知识星图、1,538 节已核验 MOOC 视频、力扣 Hot100 的 100 题真实追踪 3D 算法实验台与本机三语言判题、408 考研考频与 4 层防幻觉 AI 全真模拟卷、以及 FSRS 错题复习与个性化学习规划整合在同一个本机学习空间中。

- **纯外部 API 推理**：不安装本地大模型或 GPU/CUDA 运行时，密钥仅存本机 `.env`，前端与接口永不回传密钥。
- **本地数据隐私优先**：个人资料、笔记、作答记录、计划与向量索引默认全部保存在本机 `.xueya-data/`（SQLite + SHA-256 内容寻址原件库）。
- **工程诚实与可验证**：严格区分“资料原文依据”与“模型补充解释”；付费调用结果不明标记 `unknown` 且不静默重试；考试进行中服务端硬性阻断 AI 解答。

---

## 一、核心功能与真实技术亮点

### 1. 课程学习中心（3D 书架 · 知识星图 · 1,538 节视频课）
- **8 门 CS/AI 核心课程**：数据结构、计算机组成原理、操作系统、计算机网络、数据库系统、机器学习、深度学习、AI Agent，共 **76 章、413 个知识点、1,466 道审校题**与 **15 道带服务端隐藏测试集的数据结构编程题**（需开启 `XUEYA_CATALOG_ENABLED=1` 并完成首次目录导入）。
- **程序化 3D 书架与交互知识星图**：书脊厚度映射课程节点体量；知识星图支持缩放、拖拽、搜索、键盘导航、收藏、掌握度状态叠加与 408 历年考频映射。
- **已核验 MOOC 视频课程库**：收录 **11 门课程、1,538 节分集视频**（含真实 BVID/分 P 与精选课时知识点/提示词），服务端持久化学习进度并与学习计划双向同步，明确区分“看完视频”与“真正掌握”。

### 2. 算法学习与 100 题 3D 算法交互实验室
- **零幻觉 `sys.settrace` 执行追踪**：不依赖大模型“脑补”算法动画，而是将 Hot100 **全部 100 道官方 Python 题解**（含 LRU、MinStack、Trie、MedianFinder 4 道有状态设计题）在隔离 `-I -B` 子进程中通过 `sys.settrace` 采集真实执行行与变量快照，输出与标准样例校验一致后驱动 **12 类 3D/交互可视化器**（网格、矩阵、数组、DP、树、链表、图、字符串、栈/队列、回溯、设计类、标量），支持单步、播放/调速、3D 拖拽旋转与代码行实时联动。
- **本机自动探测三语言判题 + AI 复杂度诊断**：`judge_toolchain.py` 通过路径、版本与最小编译运行探针自动检测本机 **Python 3 / C++17 (`g++`) / Java 21 (`javac`/`java`)**，自动构造 `ListNode`/`TreeNode` 用例并逐例比对（官方题解自测覆盖率：Python **96/100**、C++17 **90/100**、Java 21 **90/100**，支持题全通过）；支持按需调用外部模型进行时空复杂度与边界风险诊断。

### 3. 408 考研学习中心（18 年考频 · 4 层防幻觉 AI 全真组卷）
- **18 年考频与专项刷题**：内置 2009–2026 共 **846 条** 408 真题考频索引、按科按章专项练习、错因归类与历年原卷外部溯源链接。
- **47 题 / 150 分全真定时模考**：覆盖 40 道单选（80 分）+ 7 道综合应用大题（70 分），服务端权威倒计时、逐题自动保存、全屏沉浸作答；**考试进行期间服务端中间件自动拦截全部 AI 问答接口（`409 EXAM_AI_FORBIDDEN`）**防止作弊。
- **4 层防幻觉 AI 原创全真卷引擎**（`backend/xueya/catalog_ai_exam.py` + `exam_verifiers.py`）：
  1. **结构门禁**：拦截矛盾题干、选项异常、分值不符；
  2. **15 个确定性 CS Python 求解器验算**：涵盖线性探测哈希、层次建树、FIFO 页面置换、地址划分、银行家安全性/请求、直接相联 Cache、总线突发传输、AMAT、指令编码、流水线周期、CPU 性能、CIDR 子网、RTT、TCP 慢启动；
  3. **独立盲做重解**：由另一轮 LLM 在**看不到参考答案和解析**的前提下独立求解并核对答案一致性；
  4. **独立教学语义审校**：通过后以单事务原子写入当前账号私有模拟卷，绝不污染公共题库。

### 4. 个人资料库与有据 AI 问答（RAG + MCP + Auto-RAG）
- **多资料库、原位研读与多模态音视频闭环**：支持创建独立个人资料库、批量上传 `PDF / DOCX / PPTX / MD / TXT`、隔离多进程解析（含 Zip 炸弹与 XXE 防护、代码块/公式/表格原子分块），研读抽屉支持目录、正文与流式限定范围问答同屏联动，点击引文芯片直接高亮回跳原文；资料库内同步集成**课堂录音分段转写入库**、**课程视频研读**（`Kimi K3.1 Pro` 原生视频画面理解 + `MiMo ASR` 独立音轨转写 + `DeepSeek` 跨模态融合整理并存入资料库检索）以及**单人/双人复习播客生成**。
- **零 API 费用便携 8B 向量包**：仓库随附经 SHA-256 与 L2 归一化校验的 **Qwen3-VL-Embedding-8B（4096 维）**预计算向量包（`资料库/portable/` 518 片段 + `materials/stack-queue/portable/` 178 片段），首次使用 0 外部调用自动安装；检索支持词法 BM25 + 向量余弦 + RRF 混合融合、跨库轻量预筛与检索快照缓存/并行优化。
- **双模式有据生成与防幻觉护栏**：
  - **资料增强模式（默认）**：支持按需 Auto-RAG（`XUEYA_QA_AUTO_RAG=1` 时由模型通过原生 `tool_choice=auto` 自主决策直答或调用 `search_course_knowledge`），结合实时 `EvidenceVersionGuard` 在流式生成中如发现资料被删改立即撤回过期正文。
  - **仅资料严格模式**：输出结构化 `claims`，经分片 `EvidenceReviewer` 语义核验与 `AnswerRepair` 原文摘录兜底，证据不足明确拒答，绝不伪造出处。
- **官方 MCP SDK 治理**：进程内集成官方 Python `mcp` SDK（含独立 Stdio MCP Server），提供 JSON Schema Draft 2020-12 参数校验、作用域绑定与只读工具白名单；在明确多领域复合学习分析请求下触发多轮 `ReadOnlyWorkflow` Planner 与持久化 `DurableAgent`。

### 5. 错题巩固、FSRS 复习、学情分析与桌宠「小星」
- **FSRS 间隔复习与错题闭环**：采用 `fsrs` 重放调度与三类错题归类（课程资料 / 算法 / 408），区分客观判分、AI 参考评阅、人工修正与自评。
- **个性化学习计划与不可变学情快照**：计划任务经 DAG 先修依赖校验与跨科每日时间预算排程，草稿需显式采用；学情报告基于固定截止时间快照，定时分析默认关闭外部自动外发，须账号显式知情同意。
- **桌面学习伙伴「小星」**：使用与课程隔离的系统指南知识库（`docs/guide/` + `materials/system-guide/`），内置本地词法短回路门控与合法路由白名单，可一键跳转站内功能页；通用学习问题支持 SSE 流式与按需检索。
- **个性化主题与无障碍**：内置 8 套明暗主题预设（标注 WCAG AAA 对比度）、阅读排版自定义与减少动态效果适配；所有界面样式与图标字体本地提供，无需外部 CDN。

---

## 二、系统架构与核心代码索引

```mermaid
flowchart TB
  FE["前端界面 (HTML/CSS/JS · IndexedDB + BroadcastChannel + SSE流式)"]
  HOST["统一宿主 backend/xueya/server.py + app.py (FastAPI · 127.0.0.1)"]
  DB["本地存储 SQLite (平台v3 + Catalog v5 + personal_libraries) + SHA-256 FileStore + 持久作业队列"]
  AI["AI 核心: Agent.policy_stream / Auto-RAG / 严格模式 EvidenceReviewer / ReadOnly Planner / 官方 MCP SDK"]
  EXAM["408 引擎: catalog_exam + catalog_ai_exam (4层审校 + 15 CS求解器) + 考中防作弊锁"]
  ALGO["算法实验台: algorithm_demo (100题 sys.settrace) + code_runner/judge_compiled (Py/C++/Java)"]

  FE <-->|HTTP / SSE| HOST
  HOST --> DB & AI & EXAM & ALGO
  AI --> DB
  EXAM --> DB
```

| 能力领域 | 后端核心代码 | 前端核心代码 |
|---|---|---|
| 统一宿主、鉴权、考中禁 AI、预算 | `backend/xueya/server.py`, `app.py`, `account.py`, `execution_budget.py` | `frontend/index.html`, `frontend/js/app.js`, `account.js` |
| 主问答、Auto-RAG、严格核验、提示词 | `backend/xueya/agent.py`, `auto_rag.py`, `qa_policy.py`, `evidence_review.py` | `frontend/js/services/chat-service.js`, `ui/workspace-views.js` |
| RAG 解析、分块、向量、便携包、资料库 | `backend/xueya/rag_service.py`, `rag_parse.py`, `rag_search.py`, `personal_libraries.py`, `portable_corpus.py` | `frontend/js/knowledge-base.js`, `ui/library-chat-scope.js` |
| MCP 协议与多轮只读 Planner / 持久运行 | `backend/xueya/mcp_core.py`, `mcp_server.py`, `durable_agent.py`, `backend/agent/orchestrator.py`, `planner.py` | `frontend/js/services/agent-run-ui.js`, `ui/mcp-trace.js` |
| 8 门课 3D 书架、星图、视频课 | `backend/xueya/catalog.py`, `catalog_api.py`, `course_records.py`, `code_practice.py` | `frontend/js/course-books.js`, `course-star-map-v2.js`, `course-center.js`, `courses-workspace.js` |
| Hot100 3D 算法实验台与三语言判题 | `backend/xueya/algorithm_demo.py`, `code_runner.py`, `judge_toolchain.py`, `judge_compiled.py` | `frontend/algorithm-demo.html`, `frontend/js/algorithm-lab.js`, `practice-view.js` |
| 408 考研中心与 4 层 AI 组卷 | `backend/xueya/catalog_exam.py`, `catalog_ai_exam.py`, `exam_verifiers.py`, `question_audit.py` | `frontend/js/exam408-center.js`, `exam-workspace.js` |
| 音视频闭环（录音转写、视频研读、复习播客） | `backend/xueya/media_workspace.py`, `video_study.py`, `learning_ui_api.py` | `frontend/js/media-workspace.js`, `frontend/css/workbench.css` |
| 学习计划、FSRS 复习、学情分析、小星 | `backend/xueya/space_planning.py`, `practice_analysis.py`, `companion_api.py`, `backend/agent/review_service.py` | `frontend/js/plan-workbench.js`, `analysis-view.js`, `study-companion.js` |

---

## 三、快速启动

### 环境要求
- **Python 3.11+**（运行后端必需；推荐 3.12 / 3.13）
- **Node.js 20+**（仅运行前端测试或重新编译 Tailwind 样式时需要，日常运行服务不依赖 Node.js）
- **可选本机多媒体工具**：如需使用课程视频研读（提取音轨与时长校验），请在本机安装 `ffmpeg` 与 `ffprobe` 并加入 `PATH`；未安装时仅提示并禁用视频研读，不影响录音转写、播客与其他核心功能。
- **可选本机编译器**：如需在 Hot100 中本地编译运行 C++17 / Java 21，请安装 `g++`（如 MinGW-W64）与 JDK；缺失时系统自动降级提示，不影响 Python 判题与其他功能。

### 1. 安装依赖与配置环境变量

```powershell
# 1) 创建虚拟环境并安装锁定依赖
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.lock

# 2) 复制配置模板为本机 .env（切勿提交 .env）
Copy-Item .env.example .env
```

在 `.env` 中至少配置：
- `DEEPSEEK_API_KEY`（文本问答、计划、分析、AI 组卷所用 OpenAI 兼容接口密钥）
- `XUEYA_CATALOG_ENABLED=1`（**重要**：启用 8 门课 3D 书架、知识星图、408 考研中心与编程判题）
- 如需语义向量检索，配置 `RAG_EMBEDDING_API_KEY`（配套 `Qwen3-VL-Embedding-8B` / 4096 维可复用随仓库附带的便携向量，无密钥时自动使用本地词法检索）
- 如需开启模型自主按需 RAG 与检索性能优化，建议同时设置：
  `XUEYA_QA_AUTO_RAG=1`、`XUEYA_RETRIEVAL_SNAPSHOT_CACHE=1`、`XUEYA_RETRIEVAL_PARALLEL=1`、`XUEYA_EMBEDDING_QUERY_CACHE=1`、`XUEYA_EMBEDDING_CONNECTION_REUSE=1`

### 2. 首次初始化目录数据（全新数据库必做）

若为首次运行且启用了 `XUEYA_CATALOG_ENABLED=1`，请在启动前执行一次数据库初始化与课程/408 题库导入：

```powershell
.venv/Scripts/python.exe -m backend.xueya.cli init
.venv/Scripts/python.exe -m backend.xueya.cli catalog-migrate --backup-dir .xueya-backups/init-catalog
.venv/Scripts/python.exe -m backend.xueya.cli catalog-import --apply --backup-dir .xueya-backups/import-catalog
.venv/Scripts/python.exe -m backend.xueya.cli catalog-verify
```

### 3. 启动与停止服务

```powershell
# 自检运行环境与三语言判题工具链
.venv/Scripts/python.exe -m backend.xueya.cli doctor

# 启动统一 Python/FastAPI 服务（默认监听 http://127.0.0.1:4173/）
.venv/Scripts/python.exe -m backend.xueya.server

# 安全停止服务
.venv/Scripts/python.exe -m backend.xueya.cli stop
```

Windows 也可双击根目录的 **`一键启动学涯.cmd`** 或运行 `scripts/start.ps1`。启动后浏览器访问 `http://127.0.0.1:4173/`。

> 开发时如修改了前端 Tailwind utility 类，运行 `npm ci` 后执行 `.venv/Scripts/python.exe -m scripts.build_frontend_styles` 重新生成 `frontend/css/utilities.css`。

---

## 四、关键环境变量说明（以 `backend/xueya/config.py` 为准）

| 变量名 | 默认值（代码） | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` | 空 / OpenCode Go / `deepseek-v4.1-flash` | 主文本模型（OpenAI 兼容接口） |
| `XUEYA_CATALOG_ENABLED` | `1`（启动自动初始化空库） | 挂载 8 门课 3D 书架、星图、408 中心与隐藏用例编程判题 |
| `XUEYA_QA_AUTO_RAG` | `0`（推荐设 `1`） | 开启原生 `tool_choice=auto` 按需检索（需上游支持原生工具调用） |
| `RAG_EMBEDDING_API_KEY` / `RAG_EMBEDDING_PROVIDER` / `RAG_EMBEDDING_MODEL` / `RAG_EMBEDDING_DIMENSION` | 空 / `moark-qwen` / `Qwen3-VL-Embedding-8B` / `4096` | 向量检索与新建索引服务；无密钥时自动降级词法检索 |
| `RAG_OCR_API_KEY` / `RAG_OCR_PROVIDER` / `RAG_OCR_MODEL` | 空 / `mistral`（可选 `moark-mineru`） | 扫描版 PDF 分批 OCR（按需显式确认调用） |
| `RAG_RERANK_API_KEY` / `RAG_RERANK_MODEL` | 空 | 可选外部重排服务（适用于 `/api/platform/rag/search` 等接口） |
| `IMAGE_BASE_URL` / `IMAGE_API_KEY` / `IMAGE_MODEL` | 空 / 空 / `mimo-v2.6-flash` | 独立视觉理解模型（永不回退文本模型） |
| `VIDEO_BASE_URL` / `VIDEO_API_KEY` / `VIDEO_MODEL` | OpenCode Go / 复用文本密钥 / `kimi-k3.1-pro` | 课程视频原生画面理解模型（配合 `ASR_MODEL` 与主模型融合总结） |
| `AUDIO_BASE_URL` / `AUDIO_API_KEY` / `AUDIO_MODEL` / `ASR_MODEL` | 空 / 空 / `mimo-v2.5-tts` / `mimo-v2.5-asr` | 独立语音识别与朗读服务 |
| `TAVILY_API_KEY` | 空 | 可选公网搜索（仅显式开启联网、非仅资料模式、非私密查询触发） |
| `AI_THINKING_CAPABILITY` | `unknown` | 上游深度思考支持状态（`enabled` / `disabled` / `unknown`） |
| `XUEYA_RETRIEVAL_SNAPSHOT_CACHE` / `XUEYA_RETRIEVAL_PARALLEL` / `XUEYA_EMBEDDING_QUERY_CACHE` / `XUEYA_EMBEDDING_CONNECTION_REUSE` | `0`（推荐设 `1`） | 本地检索快照缓存、词法/向量并行、查询向量缓存与连接复用 |
| `AI_RUN_MAX_MODEL_CALLS` / `AI_RUN_MAX_OUTPUT_TOKENS` / `AI_RUN_BUDGET_CNY` | `10` / `32768` / `0` | 单次请求/作业的调用次数、输出 Token 与可选人民币硬上限 |
| `XUEYA_REQUIRE_LOCAL_TOKEN` | `1` | 保护本机可计费接口与平台接口需携带会话令牌 |

---

## 五、测试与离线验收命令

以下命令均使用隔离数据与受控上游，**不产生任何外部付费 API 调用**：

```powershell
# 1. 全量后端隔离回归测试（清除密钥并阻断一切非回环出网）
.venv/Scripts/python.exe -m scripts.check_isolated pytest -q

# 2. 前端单元与集成测试（需 Node.js 20+）
node scripts/test.js --frontend

# 3. 依赖一致性、官方 MCP Stdio 与三语言工具链自检
.venv/Scripts/python.exe -m pip check
.venv/Scripts/python.exe -m backend.xueya.mcp_server --check
.venv/Scripts/python.exe -m backend.xueya.judge_toolchain --probe

# 4. Hot100 Python 官方题解判题覆盖率自测
.venv/Scripts/python.exe -m backend.xueya.code_runner --self-check --languages python

# 5. 离线检索质量基准（evals/acceptance 60 问固定评测集）
.venv/Scripts/python.exe -m scripts.check_quality --repeats 1

# 6. 启动无密钥、无出网的隔离预览实例（用于演示排练或自动化巡检）
.venv/Scripts/python.exe scripts/run_isolated_server.py --port 4199 --data-dir .tmp/iso-preview
```

---

## 六、仓库目录与核心文档

| 目录 / 文件 | 用途 |
|---|---|
| `frontend/`、`shared/` | 浏览器前端页面、样式、状态存储、离线规则与本地静态资源 |
| `backend/xueya/` | 统一 FastAPI 宿主、SQLite、作业队列、RAG、MCP、408 引擎、算法追踪、判题器与账本 |
| `backend/agent/`、`backend/providers/` | 学习领域逻辑（证据核验、FSRS 复习、规划、学情、媒体）与外部模型适配 |
| `scripts/` | 启动、备份恢复、目录迁移导入、样式构建与浏览器验收工具 |
| `tests/`、`tests_python/`、`evals/` | 前后端自动化回归测试与原创离线检索评测集 |
| `materials/`、`资料库/`、`demo/` | 共享课程资料、便携 8B 向量包与演示素材 |
| `docs/guide/` | 桌宠「小星」使用的系统指南知识库源文档 |
| `docs/api-contracts.md` | HTTP / SSE 核心接口契约 |
| `docs/platform-guide.md` | 本机运维、备份恢复与数据目录指南 |
| `docs/agent-mcp-guide.md` · `docs/mcp-platform.md` | Agent 与官方 MCP 工具使用/开发说明 |
| `docs/rag-integration.md` · `docs/contracts/` | RAG、个人资料库、PDF/OCR 与学习服务边界契约 |
| `docs/resources/course-source-verification.md` | 11 门 MOOC 视频课程来源核验记录 |

---

## 七、能力边界与安全说明

1. **本机服务与代码执行边界**：服务默认仅监听 `127.0.0.1`。Hot100 与课程编程的本地代码运行是**本机单用户便利执行器（临时目录 + 子进程 + 超时与输出上限），不是强安全沙箱**，请勿直接暴露至公网或不可信多租户环境。
2. **外部服务与计费透明**：所有模型问答、向量化、OCR、图像理解、语音识别/合成与联网搜索均依赖对应外部 API 配置；系统记录估算 Token 账本，但不等同于供应商最终账单；付费请求超时或断连标为 `unknown`，绝不自动重试。
3. **证据与内容边界**：默认资料增强模式允许模型补充通用知识，仅资料严格模式才会做逐句语义核验；408 站内固定题与 AI 原创卷不冒充官方历年真题原卷；受控离线测试结果不代表真实在线模型质量或长期教学效果已获学术验证。
