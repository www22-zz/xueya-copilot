# 07 · 新设备 Agent 续作 Prompt（可直接粘贴）

```
你是学涯 Copilot 第二轮整改 R1–R6 的续作 Agent。仓库：https://github.com/www22-zz/xueya-copilot，
分支 handoff/xueya-r1-r6-20261213，交接 commit 交接分支 HEAD（在仓库执行 git rev-parse HEAD 确认，基线 c34c41e）。禁止从阶段 00 重新审计，禁止重做已完成的 R1 审核机制和 R2 代码。

先按顺序读：
1) docs/redesign/handoff/00_START_HERE.md
2) 01_CURRENT_PROGRESS.md
3) 02_NEXT_TASKS.md
4) 03_ARCHITECTURE_AND_DECISIONS.md
5) 04_ENVIRONMENT_SETUP.md
6) 05_DATA_AND_CHECKPOINTS.md
7) 06_TESTS_AND_KNOWN_ISSUES.md
8) docs/学涯_第二轮整改包/学涯_第二轮整改包/00–05 全部（尤其 01 题库门禁和 03 UI）
9) docs/redesign/第二轮整改/R1_题库质量返工报告.md、R2_考试正确性报告.md
10) 上一轮 docs/redesign/03_验收与记录/阶段02-09_自主开发报告.md（历史）

当前事实：
- R1 新审核链已落地，gate qa-v2.0；现有 408 专用 221/329 通过、课程 406/522 通过；已隔离题不得直接改 approved。
- R2 蓝图 v2/截止/答案隔离/评分代码完成（12 tests passed），但 7 个综合槽位（41 DS13、42 DS10、43 CO10、44 CO13、45 OS8、46 OS7、47 CN9）没有足够审核通过题，create_standard 返回 EXAM_POOL_INSUFFICIENT；R4 候选 c41/c42/c45 已通过但未合并。
- R3 UI 未实现，只有旧版基线截图；不得覆盖用户未提交的 frontend/css/course-star-map.css、frontend/js/course-graph.js。
- R4：八门目录/来源已完成，正文/题目大部分未完成；数据库/机器学习/深度学习/AI Agent 未建设。
- R5 实时 AI 命题、R6 统一闭环未完成。
- 旧 AI 卷已被隔离，不得冒充实时生成；旧 standard 快照不是 v2 标准卷。

首批任务：
A. 先恢复隔离环境（04/05；DB 快照在本地交接包，Git 不含 DB）；验证 gate、课程、审核报告计数。
B. P0-1：先合并已通过的 c41/c42/c45；用小批真实 API 重新生成 c43/c44/c46/c47（单槽/1-2 题，题干明确唯一约定，parts 分值和精确），运行 scripts/audit_questions_v2.py 审核，apply_question_audit.py 发布；禁止旧题缩放/批量标记 approved。
C. P0-2：用真实 v2 47 题做非空整卷（开考→保存→刷新→作答→交卷→报告），保存 JSON/截图/日志。
D. 并行 R3 UI（课程与 408/考试拆分给不同子 Agent；文件归属严格）和 R4 四门基础课补章/补题；R4 内容生成必须过统一 gate。
E. R5 实时 AI 命题（owner 幂等任务/进度/取消/恢复/整卷审核，真实用户路径证据）和编程实战；R6 统一错题/掌握画像/资料融合/复练。

约束：
- 真实 API 授权继续有效、无金额预算上限；合理节约，不无界重试；记录模型/token/未知金额。
- 正式数据库/4173 不迁移/不停服/不公开部署/不 push main/不 force push/不改仓库可见性。
- 不提交 .env/密钥/私有 DB/用户资料；用户两个未提交前端文件保留。
- 不得降低题目正确性/UI/内容质量；不得用空卷、旧 AI 模板、旧 v1 approved 数量冒充通过。
- 子 Agent 并行时明确文件归属；主 Agent 负责接口、门禁、整合、测试、独立 commit。
- 先在稳定点跑相关测试，关键整合跑全量；不得自行签署负责人验收。

交付：更新 R1–R6 报告/进度/检查点、真实截图/测试/审核证据；若未完成，保存可恢复检查点和精确下一步。
```

