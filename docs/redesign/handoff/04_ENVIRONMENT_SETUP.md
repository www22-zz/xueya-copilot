# 04 · 环境搭建与启动

## 版本/依赖

- Python 3.13.9（`.venv` 已存在；FastAPI 0.143.2、Uvicorn 0.54.0、Pydantic 2.14.1、MCP 2.3.0；httpx、pytest、playwright）。
- Node.js v24.24.0（本机由 Codex 运行时提供；新设备可安装 Node ≥18）。
- Chrome 158.0.8127.108（Playwright 使用系统 Chrome，路径 `C:/Program Files/Google/Chrome/Application/chrome.exe`）。
- Windows PowerShell；所有命令在仓库根目录执行。

安装/修复：
```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt  # 若文件不存在，按 README/现有依赖安装
npm ci   # 可选；前端现有测试用 node scripts/test.js --frontend
```

## 环境变量（名称，不含值）

复制 `.env.example` 为 `.env`（不要提交）并配置：
- `MIMO_BASE_URL`, `MIMO_API_KEY`, `MIMO_MODEL`（真实 AI）
- `TAVILY_API_KEY`（联网搜索，可选）
- `XUEYA_DATA_DIR`（隔离数据目录）
- `PORT`（隔离服务端口，建议 4198）
- `XUEYA_CATALOG_ENABLED=1`（仅隔离开发；生产默认 0）
- `XUEYA_AUTO_IMPORT_STACK=0`、`XUEYA_AUTO_IMPORT_CORPUS=0`、`XUEYA_AUTO_IMPORT_DEMO=0`（隔离测试）
- `XUEYA_REQUIRE_LOCAL_TOKEN` 等按现有配置；不要改生产默认。
- 真实密钥只在本地 `.env`（gitignore）；禁止写入仓库/文档/日志。

## 数据库恢复/初始化

- 交接快照：`C:\Users\12638\Downloads\xueya_handoff_20261213\delivery-r1.sqlite`
  SHA256 `fc02056da4593880698efc432177707b59e093c738e3bb29b41af98eaa7d0008`。
- 恢复：
```powershell
New-Item -ItemType Directory -Force .tmp\delivery\db | Out-Null
Copy-Item <handoff>\delivery-r1.sqlite .tmp\delivery\db\workspace.sqlite
Remove-Item .tmp\delivery\db\workspace.sqlite-wal,.tmp\delivery\db\workspace.sqlite-shm -ErrorAction SilentlyContinue
```
- 新 DB 建 schema：`.venv\Scripts\python.exe -m backend.xueya.cli --help`（现有 CLI），或调用 `apply_schema(db)`；catalog 需显式迁移，生产禁止自动迁移。
- 不要让正式 4173 使用此隔离目录。

## 启动隔离服务

```powershell
$env:TEMP="<repo>\.tmp\pytest-temp"; $env:TMP=$env:TEMP
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
$env:XUEYA_DATA_DIR="<repo>\.tmp\delivery\db"
$env:PORT="4198"
$env:XUEYA_CATALOG_ENABLED="1"
$env:XUEYA_AUTO_IMPORT_STACK="0"; $env:XUEYA_AUTO_IMPORT_CORPUS="0"; $env:XUEYA_AUTO_IMPORT_DEMO="0"
.venv\Scripts\python.exe -m backend.xueya.server
```
打开 `http://127.0.0.1:4198/#space/learn`、`/#space/exam408`。测试账号在隔离 DB 中（不建议写入仓库；首次启动可通过注册接口新建本地账号）。正式服务 4173 不动。

## 测试

```powershell
$env:TEMP="<repo>\.tmp\pytest-temp"; $env:TMP=$env:TEMP
.venv\Scripts\python.exe -m pytest -q tests/python/test_question_audit_v2.py tests/python/test_stage06_catalog_exam.py tests/python/test_stage09_learning_loop.py
.venv\Scripts\python.exe -m pytest -q   # 全量，关键节点再跑
# 前端（Node 在 PATH 时）：
node scripts/test.js --frontend
```

## Windows/Linux 差异/已知坑

- Windows 默认系统 TEMP 可能 ACL 拒绝 SQLite/Playwright 临时文件；必须把 TEMP/TMP 指向仓库内可写目录。
- Playwright 需要可写 TEMP；Chrome 路径按系统改。
- Python 无法直接写 `C:\Users\...\Downloads`（本机 ACL/策略），数据库快照先写仓库 `.tmp` 再由 PowerShell 复制；新设备按实际权限调整。
- 路径/中文编码：Python 用 UTF-8；禁止用 PowerShell `Get-Content` 直接 `json.load`（可能编码/控制字符问题），用 Python 读文件。
- SQLite 必须用 backup API 或一致性快照；不能只复制主文件而忽略 WAL。
- 生产 catalog gate 默认关闭；不要用隔离 DB/改环境变量启动正式服务。
