# 证据 01 · 环境、仓库与运行基线

采集时间：2026-12-13 00:34–01:05（Asia/Shanghai）
采集方式：只读命令；未修改业务代码、未写数据库、未调用付费 API、未停止运行中的 4173 服务。

## 1. 仓库与 Git

| 项 | 值 | 命令/来源 |
|---|---|---|
| 仓库根 | `C:\Users\12638\Desktop\web` | pwd |
| 当前分支 | `codex/knowledge-map-continuous`（追踪 `origin/main`） | `git status -b` |
| HEAD | `0592dbb51726032e400db70d1323ad96a4fb6a2d`，2026-12-12 01:10:09 +0800，Merge PR #26 | `git log -3 --format=...` |
| 未提交改动 | 2 个用户改动：`frontend/css/course-star-map.css`、`frontend/js/course-graph.js`（+63/−22）；审计未触碰 | `git status --porcelain` / `git diff --stat` |
| 远端 | `https://github.com/www22-zz/xueya-copilot.git`（审计未 fetch/push） | `git remote -v` |

> 未提交改动内容：course-graph.js 将“整块重绘+容器入场动画”改为“按节点增量更新+节点级 cg-enter 动画”，并移除 wheel 重复绑定；course-star-map.css 相应把入场动画选择器从 `.cg-nebula.cg-enter` 改为节点自身 `.cg-enter`。这是用户正在进行中的动效修改，阶段 00 只记录、不评审、不覆盖。

## 2. 技术与运行入口

| 项 | 实测值 | 依据 |
|---|---|---|
| 后端 | Python 3.13.9（`.venv\Scripts\python.exe`，Anaconda 打包 MSC v.1929 64bit） | `python --version` |
| Web 框架 | FastAPI 0.143.2 / Uvicorn 0.54.0 / Pydantic 2.14.1 / MCP 2.3.0 | `pyproject.toml` |
| 前端 | 原生 HTML/CSS/JS（无构建步骤）；`frontend/index.html` 46,374 B | `package.json`、`frontend/index.html` |
| 统一主程序 | `backend/xueya/server.py`（`python -m backend.xueya.server` 或 `一键启动学涯.cmd`） | `backend/xueya/server.py`、README |
| 静态与 API 装配 | `backend/xueya/app.py`（`create_app`） | 路由枚举脚本 |
| 数据库 | SQLite 单库 `.xueya-data/workspace.sqlite`，schema `user_version=3` | `backend/xueya/database.py:10`、只读 PRAGMA |
| 数据目录 | 默认 `<repo>/.xueya-data`，可由 `XUEYA_DATA_DIR` 覆盖 | `backend/xueya/config.py:117` |
| 前端构建标识 | `frontend/index.html:25` = `2026-11-15-unattended-overhaul-1`；`backend/xueya/config.py` UI_BUILD 同值 | grep |
| 运行中实例 | 127.0.0.1:4173，PID 23816，instanceId `590657e4…`；`/api/health` 200，engine=`xiaomi-mimo`，model=`mimo-v2.6-flash`；账号已启用、当前请求未认证 | 只读 GET；`.xueya-data/server.json`（stopToken 不记录） |

## 3. 环境变量名（仅名称/是否配置，不读取值）

`.env` 存在（902 B），其中**已配置（非空）**的变量名：
`MIMO_API_KEY`、`MIMO_BASE_URL`、`MIMO_MODEL`、`TAVILY_API_KEY`、`XUEYA_PRESERVE_LEGACY_DATA`、`XUEYA_AUTO_IMPORT_DEMO`、`XUEYA_DATA_DIR`、`RAG_OCR_PROVIDER`、`RAG_OCR_API_KEY`、`RAG_OCR_BASE_URL`、`RAG_OCR_MODEL`、`RAG_OCR_REVISION`、`RAG_OCR_TIMEOUT_SECONDS`、`RAG_EMBEDDING_PROVIDER`、`RAG_EMBEDDING_API_KEY`、`RAG_EMBEDDING_BASE_URL`、`RAG_EMBEDDING_MODEL`、`RAG_EMBEDDING_DIMENSION`、`RAG_EMBEDDING_REVISION`、`AI_RUN_MAX_MODEL_CALLS`、`AI_RAG_GENERAL_FALLBACK`。
`.env.example` 写明的可配置名称共 55 个（MIMO_*、RAG_*、AI_*、XUEYA_*），含 `AI_RUN_BUDGET_CNY`/`AI_INPUT_CNY_PER_MILLION`/`AI_OUTPUT_CNY_PER_MILLION` 等金额预算项；**当前 .env 未配置金额预算项，后端默认 `run_budget_cny='0'`＝不启用金额上限**（见安全证据 B5.1）。
`.env.team-embedding` 不存在；`.env.team-embedding.example`（372 B，空密钥模板）存在。

## 4. 工具链探测（判题相关）

`python -m backend.xueya.judge_toolchain --probe` 实际输出摘要：Python 3.13.9 available；g++ 16.2.0（`C:\MinGW_c23\mingw64\bin\g++.EXE`）available；JDK 21.0.12 available。
Node.js：系统 PATH 无 `node`/`npm`；仅在 Codex 运行时内发现 Node v24.24.0，前端回归用其执行成功（见证据 04）。`node_modules` 无 playwright/puppeteer/tailwindcss。
Playwright：`.venv` 已装 Python playwright 1.64.1，但自带浏览器缓存为空；本机 Chrome 158.0.8127.108 可被 headless 驱动。

## 5. 数据与备份位置

| 项 | 值 |
|---|---|
| 主库 | `.xueya-data/workspace.sqlite` 357,928,960 B（约 341 MiB，WAL 另有 370,832 B） |
| 原件 | `.xueya-data/files/` 41 个内容寻址文件，合计 101,110,942 B |
| 既有备份 | `.xueya-backups/storage-repair-20261118-123633.sqlite` 355,016,704 B，只读校验 `PRAGMA integrity_check=ok`、user_version=3、entities=7903（快照日期 2026-11-18）；另 `.xueya-backups/rag-swap-20261118-093907/`（向量换库备份，manifest+files） |
| 备份命令 | `python -m backend.xueya.cli backup <dir>` / `restore <备份> <新目录>`；实现使用 SQLite backup API + SHA256 清单（`backend/xueya/backup.py`），文档见 `docs/platform-guide.md:99-110` |
