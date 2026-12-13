# 02_NEXT_TASKS —— 剩余任务、优先级、依赖与验收

> 原则：不重做已完成部分；先恢复/验证，再扩展；所有内容必须走 v2 质量门禁；不手写 approved、不把隔离题计入有效题库、不用假数据。
> 完成定义：代码/数据 + 真实业务路径或真实 API 证据 + 可复现命令 + 测试/截图，缺一不可。

## P0（接手后按顺序做，决定“当前成果是否可交付”）

### P0-1 补跑全量回归并修复回归
- 背景：最新两次改动（R6 exam408 复练：backend/xueya/catalog.py、frontend/js/practice-view.js + tests/python/test_r6_exam408_retry.py；R5 实时命题调参：backend/xueya/catalog_ai_exam.py）只跑了针对性测试，**全量 pytest 尚未在最新 HEAD 上重跑**。
- 命令：
  - `.venv\Scripts\python.exe -m pytest -q`
  - `node scripts/test.js --frontend`
  - 如失败：先复现、再修；不得删测试/降低断言来通过。
- 依赖：无。
- 验收：pytest 0 failed（预期 1245+7 左右 passed、19 skipped，以实际为准）；前端 77+ passed；失败项有解释/修复。
- 相关文件：tests/python/**、backend/xueya/catalog.py、frontend/js/practice-view.js。

### P0-2 集成 R1 第二批 15 道已 approved 的 408 修复
- 背景：backend/xueya/data/redesign/r1-leftover-repairs.json 有 36 道候选；真实审核 merged 结果为 15 approved / 1 rejected / 20 课程未审。**只集成 15 approved 的 408 题（14? 以 merged 报告 approved id 为准：408 CO 8 + 408 DS 7）**；课程 20 道严禁集成。
- 步骤（务必先备份）：
  1. 备份 .tmp/delivery/db/workspace.sqlite；
  2. 从 audit-v2-leftover-merged.json 取 approved id（当前 15），从 r1-leftover-repairs.json 取这些 id 的 version=2 完整题目；按同 id 替换 exam408-generated.json 中对应题（保留历史版本与隔离记录）；
  3. `.venv\Scripts\python.exe -m scripts.apply_question_audit --report backend/xueya/data/redesign/audit/audit-v2-leftover-merged.json --source backend/xueya/data/redesign/exam408-generated.json --data-dir .tmp/delivery/db --apply --update-source`
  4. 核对 active +15 / quarantined −15 / versions +15、旧版本保留、15 道 published+approved、gate qa-v2.0；重跑 scripts/acceptance_r2_standard_exam.py。
- 严禁：把 rejected `ai408b-ds-s0098`、20 道未审课程候选、其他 quarantine 题标 approved 或集成。
- 验收：DB 数字精确匹配 + 标准卷 35/35 + 15 道逐题可查询 published/approved。
- 相关：R1_隔离题修复记录.md“剩余隔离题修复第二批”、R4_证据/r1-leftover/、scripts/r1/leftover_*。

### P0-3 恢复五套预生成 AI 原创卷（当前 2/5）
- 现状：paper-01、paper-03 已成功（paper-ai-realtime-596acba… / paper-ai-realtime-28d4e0…）；paper-02 failed（43/47，AI_EXAM_AUDIT_RETRY_EXHAUSTED）；paper-04 只有 queued request（ai-exam-request-056636ac…），paper-05 未开始；后台进程已停止，manifest/checkpoint 在 .tmp/r5-pregenerated（含 manifest.json、checkpoints、evidence）。
- 恢复步骤：
  1. 先 `python scripts/r5/pregenerate_papers.py --status` 查看 manifest；
  2. **不要重跑 paper-01/03**（已成功，重复会产生新付费请求）；
  3. paper-04：先检查其 request 是否能在新的服务进程中被 JobQueue 恢复（queued 状态、job 行是否存在）；若不可恢复，用 `--papers 2,4,5 --retry-failed` 开新尝试（会产生新付费 request，需先确认用户已授权继续）；
  4. 使用当前最新 backend/xueya/catalog_ai_exam.py（已含 parts 键归一化、综合题封闭 focus、重试轮 3 候选、分级超时），提高成功率；
  5. 逐套记录 paperId/requestId/calls/tokens/list_cost/allowance/失败原因，写 R5_预生成五套卷记录.md 与 R4_证据/r5/pregenerated/。
- 验收：5/5 卷 succeeded（47 题/150 分/47 approved/owner 私有/公共池未新增）；若某套始终失败，如实保留失败证据并标注未完成，不产出部分卷。
- 防重复计费：先读 05 的请求台账；不要对已 succeeded 卷发起新请求；失败请求需用 `--retry-failed` 才产生新计费尝试。

### P0-4 交接分支/数据库快照验证
- 从 GitHub 拉取 handoff 分支；用交接包中的 DB 快照恢复，核对 SHA256 与计数（questions 1931/active 1809/published 1809/quarantined 122/versions 4146/nodes 489/leaves 413/8 课程/21 papers/331 attempts）。
- 验收：本地 SHA 与 05 一致；服务可启动；书架 8 门课程/408 首页/标准卷可生成。

## P1（核心产品价值，P0 完成后并行）

### P1-1 R1 课程 20 道候选补审
- 命令见 R1_隔离题修复记录.md（audit_questions_v2 --ids … 两批 CO/DS；然后 scripts/r1/leftover_checkpoint 合并）。
- 只把 approved 集成到对应课程 JSON（同 id v2），逐课程 apply；verify-only 叶覆盖不得下降；quarantined 相应减少。
- 验收：至少完成 20 道审核并如实统计 approved/rejected；不把 rejected 集成。

### P1-2 R4 408 专项题库扩容
- 当前 published exam408 375（single 351+comprehensive 24），距整改包建议 1020 有差距；补充原创单选（按四科/章节分布）与可程序验证综合题，全部走 qa-v2.0。
- 文件：backend/xueya/data/redesign/exam408-generated.json、候选/audit 报告脚本（scripts/r4/、scripts/expand_exam408_bank.py 等，参考既有记录）。
- 验收：新增题全部 approved+published；exam408 池可组 v2 标准卷；不同 seed 组合不同；无近重复；不拷贝真题/教材原文；目标向 1020 靠近但不凑数。

### P1-3 五套卷完成后做真实 UI 全链路
- 用真实后端（非 fake provider）对已成功 AI 原创卷跑真实浏览器创建/轮询/进入考试/交卷/报告；截图 1440/1280；0 pageerror/0 溢出；更新 R5 实时命题记录 UI 段。
- 验收：至少 1 套完整真实 UI 流程 + 全部成功卷可进入考试。

### P1-4 最终视觉/标准卷验收刷新（数据变化后）
- 若 P0-2/P1-2 改动 408/course 数据，重跑 scripts/r3/final_course_evidence.py / final_exam_evidence.py；更新 R3_证据/course-final、exam408-final 与 R3 进展数字；旧 course-v2/exam408-v2 保留。
- 同时重跑 scripts/acceptance_r2_standard_exam.py（35/35）与浏览器 17/17。

## P2（体验/深度/边界，可并行、非阻断）

1. **R6 未开始试卷答案隔离口径**：产品决定未开始(ready)试卷是否也需答案隐藏；若需要，统一 exam_state 门禁 + 测试 + UI 提示。
2. **R5 编程实战**：为剩余 5 道 judgeReady=false 题补隐藏测试/参考解，提高判题覆盖；仍只支持 Python；可加语言支持需独立可信执行方案。
3. **TTS/ASR/图像边界**：长音频、噪声、方言、真实拍照多题一图；ASR 目前只验证 1 条 4.48s 合成语音。
4. **课程深度**：8 门课程继续补 L3 综合/实践项目/图示；保持每叶 ≥3 题且题型混合。
5. **UI 已知缺口**：收藏/考频/大纲接口未接通；课程题 difficulty/topic 为空；知识图谱仅两层；真题仅索引（846）不可作答；报告页 AI 评分未触发。
6. **R1 剩余 quarantine 分类处理**：旧 10 分综合题 4、近重复 12、同模板组 27、OS/CN 不在当前 JSON 25、其他 18；逐类决定“重写/合并/永久隔离”，不要把隔离题当有效题。
7. **文档/清理**：旧 #space/review 固定题库视图旧函数保留；历史 benchmark 脚本（check_*_live.py 等）仍硬编码旧 MiMo 文本端点，属历史工具，运行前需改到 OpenCode，或标注 deprecated。

## 建议并行分组

- 组 A（阻塞交付）：P0-1（测试）→ P0-2（R1 集成）→ P0-4（快照验证）。
- 组 B（内容/API）：P0-3（五套卷）与 P1-1（课程补审）可并行（不同数据域）；P1-2 独立。
- 组 C（验收）：P1-3/P1-4 在数据改动完成后执行。
- P2 可按空闲 Agent 并行，但不要与 P0 争抢交付库写入。
