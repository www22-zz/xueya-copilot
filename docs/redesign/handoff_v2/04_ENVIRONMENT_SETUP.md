# 04_ENVIRONMENT_SETUP —— 环境恢复、启动、测试与跨平台说明

> 本文不含任何真实 API Key、令牌或密码；请用户以私人方式提供 .env。

## 1. 基础环境

- Windows 10/11（本机）；Python 3.13.17；Node v24；浏览器使用系统 Microsoft Edge（Playwright chromium.launch(executable_path=...)，本机无 Chrome）。
- 项目根：C:/Users/24210/Desktop/web（下一台设备可能不同，按实际路径）。
- 前端无需构建即可运行；后端不需要 Node。

### Windows 恢复步骤

```powershell
cd <项目根>
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.lock
.venv\Scripts\python.exe -m backend.xueya.cli doctor
.venv\Scripts\python.exe -m backend.xueya.server
# 打开 http://127.0.0.1:4173/
```

- 也可双击“一键启动学涯.cmd”或 `scripts/start.ps1`（脚本会自动准备环境）。
- 测试：`.venv\Scripts\python.exe -m pytest -q`；前端：`node scripts/test.js --frontend`。
- 本机特定：TEMP/TMP 建议指向仓库内 .tmp 目录，避免系统临时目录权限/清理问题；浏览器验收使用系统 Edge。

### Linux/macOS

- 解释器路径改为 .venv/bin/python；其余命令相同。
- Playwright 使用系统 Chromium/Chrome 或安装 chromium；Docker/CI 可设 CHROME_PATH。
- SQLite 文件/wal 权限需可读写；隔离数据放 .tmp。

## 2. .env（本机私有，禁止提交）

模板：.env.example（仓库只含占位符）。至少包含：

- 文本（OpenCode Go）：MIMO_BASE_URL=https://opencode.ai/inference/go/openai/v1；MIMO_API_KEY=<私人 key>；MIMO_MODEL=deepseek-v4.1-flash；MIMO_SESSION_ID=<稳定字符串>。
- 音频/图像（MiMo 原生，用户已充值）：MIMO_AUDIO_BASE_URL=https://api.xiaomimimo.com/v1；MIMO_AUDIO_API_KEY=<MiMo key>；MIMO_AUDIO_MODEL=mimo-v2.5-tts；MIMO_ASR_MODEL=mimo-v2.5-asr；MIMO_IMAGE_MODEL=mimo-v2.6-flash。
- 其他可选：TAVILY_API_KEY、RAG_*（Moark embedding/OCR）等按需；完整键名见 .env.example。
- 注意：不要把 MIMO_AUDIO/MIMO_IMAGE 配到 OpenCode 端点；不要把文本 key 配到 MiMo 音频变量。

## 3. 数据恢复（从交接数据包）

1. 解压 xueya_handoff_20261213_v2.zip。
2. 校验 SHA256（见包内 SHA256SUMS.txt / 05 文档）。
3. 把 delivery-db/workspace.sqlite 复制到 `<项目根>/.tmp/delivery/db/workspace.sqlite`（如目录不存在则创建；确保同目录无残留 -wal/-shm）。
4. 核对数据库计数：questions 1931 / active 1809 / published 1809 / quarantine 122 / versions 4146 / nodes 489 / leaves 413 / courses 8 / papers 21 / attempts 331。
5. 课程 JSON、审核报告、脚本、文档已在 git 仓库；.tmp 下为检查点/缓存，按需从包中恢复。
6. 不要直接用生产 .xueya-data；它是用户真实数据，未被本轮整改触碰。

## 4. 数据库与服务

- 启动：`.venv\Scripts\python.exe -m backend.xueya.server`（或一键脚本）；默认端口 4173。
- 首次启动会创建/迁移表；如使用交付库快照，路径放在 .tmp/delivery/db。
- 写库脚本示例：scripts/import_course_incremental.py、scripts/apply_question_audit.py；写前备份，写后 verify-only。
- 检查点/重建：scripts/import_course_incremental.py --verify-only 可检查每门课叶覆盖；audit/import 脚本见 05。

## 5. 测试与浏览器验收

- 全量后端：`.venv\Scripts\python.exe -m pytest -q`（当前历史结果 1245 passed/19 skipped；最新补丁后需重跑）。
- 前端：`node scripts/test.js --frontend`（77 passed）。
- R2 标准卷：`.venv\Scripts\python.exe -m scripts.acceptance_r2_standard_exam`（35/35）；浏览器 `scripts/acceptance_r2_exam_browser.py`（17/17）。
- R3 视觉：`.venv\Scripts\python.exe scripts\r3\final_course_evidence.py` / `final_exam_evidence.py`（需要隔离 DB 副本，脚本内已参数化；真实浏览器）。
- R5 实时命题：scripts/r5/run_realtime_ai_exam.py（真实付费，先看 05 防重复计费）、scripts/r5/pregenerate_papers.py、scripts/r5/real_exam_verify.py（无模型调用）。
- R6：pytest tests/python/test_stage11_learning_loop.py、tests/python/test_r6_exam408_retry.py；浏览器证据 .tmp/r6-gap 脚本（隔离副本）。

## 6. 跨设备注意

- 本机 GitHub 凭据状态需在新设备重新检查；不要导出凭据文件。
- 数据包含交付库与检查点，必须私人转移，不上传公开仓库。
- 若新设备路径不同：脚本中均为相对路径/Path(__file__)，但 .env、TMP、浏览器路径需要按设备调整。
- Windows 上中文路径/控制台编码：Python 使用 -X utf8；PowerShell 显示中文可能乱码但文件内容 UTF-8 正常。
