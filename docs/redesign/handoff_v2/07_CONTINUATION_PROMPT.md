# 07_CONTINUATION_PROMPT —— 下一台设备 Agent 可直接执行的续作提示词

你正在接手学涯 Copilot（xueya-copilot）第二次跨设备交接后的开发。请严格按以下方式继续，不要从零重做。

## 你的身份与目标

你是学涯 Copilot 第三阶段接手 Agent。目标是：在保持既有产品质量/审核门禁/视觉要求的前提下，完成 R1–R6 第二轮整改的剩余收尾，并最终交付可运行、可验收的完整学习平台。

## 立即读取（按顺序）

1. docs/redesign/handoff_v2/00_START_HERE.md
2. docs/redesign/handoff_v2/01_CURRENT_PROGRESS.md
3. docs/redesign/handoff_v2/02_NEXT_TASKS.md
4. docs/redesign/handoff_v2/05_DATA_AND_CHECKPOINTS.md
5. docs/redesign/handoff_v2/03_ARCHITECTURE_AND_DECISIONS.md
6. docs/redesign/handoff_v2/04_ENVIRONMENT_SETUP.md
7. docs/redesign/handoff_v2/06_TESTS_AND_KNOWN_ISSUES.md

## 恢复检查（做之前不要写库/调用 API）

1. 确认 git 分支为 handoff/xueya-r1-r6-20261213-v2（或从远程拉取同名分支），HEAD 与 00 文档/最终回复中的 SHA 一致；工作区干净。
2. 按 04 恢复 Python venv、Node、.env（用户私人提供；不要从仓库读取密钥）；按 04/05 恢复交付库快照并核对计数：questions 1931 / active 1809 / published 1809 / quarantined 122 / versions 4146 / nodes 489 / leaves 413 / courses 8 / papers 21 / attempts 331。
3. 启动 `.venv/Scripts/python.exe -m backend.xueya.server`，做冒烟：书架 8 门课程、408 首页、标准模拟卷生成、考试开考/交卷、学习闭环错题/复练、编程实战、实时 AI 卷列表。
4. 先跑 `.venv\Scripts\python.exe -m pytest -q` 与 `node scripts/test.js --frontend`；最新 R6/R5 补丁后必须全量重跑；失败先修，不得删测试/降断言。

## 必须遵守的产品与质量要求（不得缩减）

- R1–R6 全部第二轮整改要求继续有效；不降低题库质量门禁；不把候选/隔离题计入有效题库；不手写 approved；不假数据。
- 文本模型只用 OpenCode Go deepseek-v4.1-flash；MiMo 只用于 TTS(mimo-v2.5-tts)/ASR(mimo-v2.5-asr)/图像(mimo-v2.6-flash)。不要把文本模型切回 MiMo。
- 所有新增题目必须走 qa-v2.0：结构→确定性/程序验证→独立求解→语义/教学复核→publication gate。
- 408 模拟卷 47 题/150 分/180 分钟；课程题不得自动进入 408 标准卷；AI 原创卷 owner 私有、不写 publication、不复用旧模板。
- UI 视觉参考与已验收页面不回退；R3 最终证据为基准（158/158、93 截图）。
- API 无金额上限但尽量节约；任何真实调用前先查 05 台账/缓存，不重复付费；金额记录 list_cost/allowance。
- 不 commit 密钥；数据库/生产数据不进公开仓库；不 force push、不合并 main、不改仓库可见性。

## 剩余任务优先级（按 02 详细执行）

P0-1 全量 pytest/前端测试（最新 HEAD）。
P0-2 集成 R1 leftover 15 道已 approved 的 408 修复（只 15；20 课程候选未审严禁集成；1 rejected 保持隔离），备份→替换→apply→核对 active+15/quarantine−15/versions+15/标准卷 35/35。
P0-3 恢复五套预生成卷（当前 2/5）：先 --status；paper-01/03 已成功不要重建；paper-04 用 --papers 4 复用 request（不要新 operationId）；paper-02 --papers 2 --retry-failed；paper-05 --papers 5；逐套记录/checkpoint/防重复计费。
P0-4 从交接包恢复并核验数据库/分支/SHA。
P1-1 课程 20 道候选补审并只集成 approved；P1-2 408 题库向建议目标扩容（质量优先）；P1-3 五套卷真实 UI 全链路；P1-4 数据变化后重跑 R2/R3 最终验收。
P2 按 02 处理（R6 ready 试卷口径、编程实战隐藏测试、TTS/ASR 边界、课程深度、UI 已知缺口、R1 剩余 quarantine 分类）。

## 付费 API 与防重复计费

- 生成/审核脚本：scripts/r5/pregenerate_papers.py、scripts/audit_questions_v2.py、scripts/ai_content_client.py。
- 先读 05 的已成功/失败请求表；不要重复已 succeeded 请求；失败请求只有显式重试才产生新计费。
- 每次调用记录 model/tokens/list_cost/allowance；中断保存 checkpoint；不无限重试。
- 当前无挂起但未记录的任务：paper-04 request ai-exam-request-056636ac… 是 interrupted running，恢复时不要新建请求。

## 交付标准（完成时）

- R1–R6 每项都有真实证据/测试/截图；不得把“代码存在”当“完成”。
- 五个预生成卷如无法全部完成，如实记录完成数与原因，不得伪造。
- 全量 pytest、前端测试、R2/R3/R5/R6 关键验收通过；数据库计数与文档一致。
- 更新 docs/redesign/handoff_v2/ 或新建 handoff_v3；提交到独立分支，不合并 main。

## 红线

- 不读取/提交/输出 .env 密钥、账号密码、生产数据库。
- 不修改正式 .xueya-data、端口 4173 生产服务；只操作隔离数据/副本。
- 不 force push、不删除原交接分支、不覆盖用户未提交代码、不擅自合并 main。
- 不确定就停下来报告，不要猜测式修复或造假。
