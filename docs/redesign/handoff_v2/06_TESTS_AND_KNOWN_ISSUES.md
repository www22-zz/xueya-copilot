# 06_TESTS_AND_KNOWN_ISSUES —— 真实测试结果、证据与未验证/风险

> 区分：Mock/隔离测试（fake provider、隔离 DB）与真实 API 测试分别标注；未执行/未在最新 HEAD 上重跑的测试如实说明。

## 1. 已执行的真实测试与证据

| 范围 | 命令/脚本 | 结果 | 备注 |
|---|---|---|---|
| 后端全量 | `.venv\Scripts\python.exe -m pytest -q` | **1245 passed / 19 skipped / 0 failed**（192.79s，约 18:53） | 在 R1 课程修复后、**R6 exam408 修复与 R5 调参前**；最新 HEAD 必须重跑 |
| R6 定向 | test_r6_exam408_retry + stage09 + stage11 | **19 passed**（lead 复核）；Agent 另报包含 catalog/exam/frontend_api 等 45 passed | 最新补丁 |
| 前端 | `node scripts/test.js --frontend` | **77 passed / 0 failed** | 最新前端改动后 |
| R2 HTTP | scripts/acceptance_r2_standard_exam.py | **35/35** | 最新 acceptance JSON 在 R2_证据/standard-exam-acceptance-latest.json |
| R2 浏览器 | scripts/acceptance_r2_exam_browser.py | **17/17** | v2 卷真实开考/作答/交卷/报告 |
| R3 最终视觉 | scripts/r3/final_course_evidence.py / final_exam_evidence.py | 课程 **102/102**、408/考试 **56/56**，合计 **158/158**，93 截图 | 冻结快照 d0117e9a…、8 课程/published 1809、三视口、0 pageerror/溢出 |
| R5 实时 UI（fake provider） | scripts/r5/ui_evidence.py | **61/61**、19 截图 | 真实 UI 交互、fake 模型；非真实付费 |
| R5 编程实战 | scripts/r5/code_ui_evidence.py | **74/74**、16 截图 | 真实本地代码执行，无付费模型 |
| R5 真实考试复核 | scripts/r5/real_exam_verify.py | **96/96**，paper-01 131/150 | 真实 HTTP、0 模型调用 |
| R5 后端 | pytest tests/python/test_stage10_ai_exam.py + stage 回归 | 7 passed / 40 passed | fake provider；真实路径见实时 AI 成功记录 |
| MiMo 媒体 | scripts/r7/verify_mimo_media_chain.py | **36/36** | 真实 MiMo TTS/ASR/图像 + 真实 OpenCode 文本路由 |
| R1 leftover | audit-v2-leftover-merged | 15 approved / 1 rejected / 20 未审 | 真实 deepseek API |
| DB 完整性 | 课程 verify-only / apply 核对 | gaps 全空；R1 课程 59/59 新版本校验 | 隔离库 |

## 2. 真实 API 证据（不是 Mock）

- OpenCode Go deepseek-v4.1-flash：真实整卷生成（paper-ai-realtime-9c6c3562…，47/47，98/150）、真实考试复核（paper-01，96/96，131/150）、预生成 2/5 成功；usage/list_cost/allowance 已记录。
- MiMo：TTS 3 音色 WAV、ASR TTS→ASR 回环逐字一致、图像识别合成算术图；文本探针出站 host=opencode.ai、model=deepseek-v4.1-flash，未串用 MiMo。
- 审核：R1 course repairs、R4 各课程、R5 实时/预生成均有真实 audit 报告；不是手写 approved。
- 反例：R5 UI 证据使用 fake provider（标注清楚），不得当真实模型验收；R5 real_exam_verify 无模型调用，只验证考试流程。

## 3. 未执行/未在最新 HEAD 验证

1. **最新 R6/R5 补丁后的全量 pytest**：必须在新设备首先执行；不能仅凭针对性测试宣布全绿。
2. R5 五套卷未完成（2/5）；paper-02 未成功、paper-04 中断、paper-05 未开始；没有 5/5 的真实证据。
3. R1 leftover 15 道 approved 未集成；20 道课程候选未审；1 rejected 未修复。
4. R4 408 题库距 1020 目标未达成；所有新增内容尚未继续扩容。
5. R6 未开始(ready)试卷答案隔离口径未定/未测。
6. TTS/ASR 边界：仅 1 条合成语音、1 张合成图；长音频/噪声/方言/真实拍照题未测。
7. 408 真题仅索引（846），不可作答；AI 评分/提示未触发（预算 0）；收藏/考频/大纲未接通。
8. 历史 benchmark/check 脚本（scripts/check_*_live.py、benchmark_general_chat.py 等）仍硬编码旧 MiMo 文本端点；不是运行时路径，运行前需改到 OpenCode，否则会误用 MiMo。

## 4. 已知问题 / 风险

- **模型稳定性**：deepseek-v4.1-flash 在综合题多步计算/语义审核上偶发误判，R5 实时整卷曾多次因个别槽位失败（已通过 parts 键归一化、封闭 focus、候选/重试、分级超时改善）；质量门禁未降级。
- **AI 审核非人工**：结论是模型 + 程序验证 + 门禁结果，不等同教师人工审核；发布内容仍需真实用户验收。
- **数据一致性**：不要直接手工改 SQLite；所有写入走脚本并备份；避免 DB 并发写（同一交付库同时跑多个写进程）。
- **安全**：.env/API Key/账号密码/生产数据不得进 Git；本次 GitHub 仓库 public，仅代码/内容/审核/文档/证据；数据包私人转移。GitHub 认证账号/提交邮箱归属需在 push 时核验（本机无 gh CLI；repo-local user 已设 www22-zz <www22-zz@users.noreply.github.com>）。
- **未决请求**：paper-04 request ai-exam-request-056636ac… 处于 running/interrupted（无部分卷）；paper-02 两次 failed；不要重复发起已成功 request。
- **运行环境**：浏览器用系统 Edge；TEMP 建议仓库内；PowerShell 中文乱码是显示问题，文件 UTF-8。
