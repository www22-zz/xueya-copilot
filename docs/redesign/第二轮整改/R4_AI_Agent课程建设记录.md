# R4 AI Agent 课程内容与题目建设记录（Agent / task-19）

日期：2026-12-13（Asia/Shanghai）　分支：remediation/r1-r6-20261213　**未 commit / 未切分支 / 未 push**
范围：仅本人写作用域（backend/xueya/data/redesign/courses/ai-agent.json、scripts/r4/agent_*.py、
backend/xueya/data/redesign/audit/audit-v2-agent-r4-*.json、本记录与 R4_证据/agent/、.tmp/r4-agent/）。
未修改 delivery DB、其他课程 JSON、backend 业务代码、frontend、共享脚本、.env；未调用 /ai-score。

## 0. 结论摘要

1. 课程结构已按 outline 对齐：新建 **9 章 48 节点** 课程 `course-ai-agent`（AI Agent，前沿课程，
   kind=platform_course，visibility=public，status=published），章节/节点 id 与
   docs/redesign/第二轮整改/课程大纲/courses/08-ai-agent.json 完全一致（ag-c01..ag-c09 / ag-cXX-nYY）。
   48 个叶节点 **contentL1 / contentL2 / example / goals / misconceptions / sourceRefs 全部非空**：
   L1 平均 165.5 字（131–209），L2 平均 441.1 字（402–513），example 最短 73 字；难度 基础 8 / 中等 39 / 较难 1。
2. 题目：**179 道候选 → 146 道 approved_v2 发布**（single 78 / multiple 36 / short 27 / fill 5），
   33 道被拒题全部隔离在 `quarantinedQuestions`（fill 27、short 5、multiple 1），不发布、不冒充通过。
   **48/48 叶节点 ≥3 道已批准题（46 个节点 3 道、2 个节点 4 道），每个节点 ≥2 种题型**（0 缺口）。
3. 自有 DB 副本全链路验证通过：基线 published 1006 / questions 1187 / attempts 331 / gate=qa-v2.0
   → 导入+发布后 **published 1152（+146，与批准数一致）/ questions 1333 / attempts 331 不变**；
   verify-only：**9 章、48 叶、covered 48、gaps={}**；自定义校验 ok=true（其它课程已发布数不变、
   每题均有关联 qa-v2 审核行 146 条、文件批准集合与 DB 发布集合完全一致）。
4. 内容全部为**离线原创撰写**（MiMo 402 期间不依赖付费生成；scripts/r4/agent_content_*.py 与
   agent_q_*.py 为人工撰写正文与题目）。审核为真实 API：**deepseek-v4.1-flash（OpenCode Go）**，
   固定走 scripts/audit_questions_v2.py 的 qa-v2 独立求解 + 语义复核。
5. 真实 API 用量（仅审核）：**246 次调用，prompt 148,496 / completion 60,194 / 合计 208,690 tokens**；
   OpenCode Go 计费返回 cost=0（订阅额度覆盖），**list_cost 0.0583908、allowance 消耗 0.03503448**（不做虚构金额）。
6. 审核通过率 146/179 = 81.6%；分题型：**single 78/78、multiple 36/37、short 27/32、fill 5/32**。
   fill 大量被拒的原因如实记录：新审核模型对"同义术语填空"判为 ambiguous，或把可接受表述以**数组**
   写入 finalAnswer（共享 fill 匹配器只接受字符串/单值），不视为可通过；未绕过门禁、未手写 approved，
   缺口改用 multiple/short 补充（见 3.3）。
7. 未完成/边界：fill 在最终题集中只占 5 道（3.4%），题型结构以单选+多选+简答为主；未做前端截图/UI 验收
   （不属于本任务卡）；未在共享 delivery DB 上执行（需 lead 集成时统一执行，见第 7 节）。

## 1. 交付物与文件清单

| 文件 | 说明 |
|---|---|
| `backend/xueya/data/redesign/courses/ai-agent.json` | 9 章 48 节点课程 + 146 approved_v2 题 + 33 隔离题 + 5 条 outline 来源（含 2026-12-13 访问版本与许可） |
| `scripts/r4/agent_common.py` | 共享配置：outline/课程/证据路径、课程常量、5 条来源的许可策略 |
| `scripts/r4/agent_plan.py` | 150 题建设计划（.tmp/r4-agent/plan.json；每叶 3 题 + 6 个重点节点 4 题；题型按章内位置轮换） |
| `scripts/r4/agent_content_a..e.py` | 48 节点 L1/L2 正文离线原创撰写（按章分组） |
| `scripts/r4/agent_content_extra.py` / `agent_content_extra2.py` | L2 二次扩写（把短于目标的节点补到 400 字以上） |
| `scripts/r4/agent_content_merge.py` | 合并正文并做字段/长度校验 → .tmp/r4-agent/content-pack.json |
| `scripts/r4/agent_gen_content.py` | 真实 API 正文生成器（402 期间保留备用，未产出内容；未写入课程） |
| `scripts/r4/agent_q_01_02.py`、`agent_q_03.py`、`agent_q_04_05.py`、`agent_q_06_07.py`、`agent_q_08_09.py` | 150 道基础题候选（按章分组，离线原创） |
| `scripts/r4/agent_q_supplement.py` / `agent_q_supplement2.py` | 29 道补题（25 道补 fill 被拒节点 + 4 道 short 被拒后的多选题替换） |
| `scripts/r4/agent_precheck.py` | 本地结构预检（production `structural_check`）+ id 分配 + 批次切分（batch/supplement） |
| `scripts/r4/agent_audit.py` | 审核调度（`--batch-size 2 --workers 2`、隔离 `--out`、可恢复 state）+ 汇总合并 |
| `scripts/r4/agent_repair.py` | 被拒题清单/修复体（repairs.json）→ 只重审失败 id 的修复批次 |
| `scripts/r4/agent_build_course.py` | 课程 JSON 组装（candidate/final/sync 三阶段，final 只收 approved_v2） |
| `scripts/r4/agent_verify.py` | 自有 DB 副本端到端验证（复制→import→apply→sync→verify-only→自定义 SQL 校验→证据） |
| `scripts/r4/agent_evidence.py` | token/allowance/审核统计/覆盖证据生成 |
| `backend/xueya/data/redesign/audit/audit-v2-agent-r4-batch-01..50.json` | 基础题分批判审核报告（50 份） |
| `backend/xueya/data/redesign/audit/audit-v2-agent-r4-supplement-01..09.json` | 补题审核报告（9 份） |
| `backend/xueya/data/redesign/audit/audit-v2-agent-r4-repair-01..02.json` | 二次补题（4 道多选替换）审核报告（2 份） |
| `backend/xueya/data/redesign/audit/audit-v2-agent-r4-final.json` | 合并报告（179 条记录，approved 146 / rejected 33，model=deepseek-v4.1-flash） |
| `docs/redesign/第二轮整改/R4_证据/agent/verify-final.json` / `verify-final.txt` | DB 副本端到端验证证据（ok=true） |
| `docs/redesign/第二轮整改/R4_证据/agent/usage.json` | token / list_cost / Go allowance 证据 |
| `docs/redesign/第二轮整改/R4_证据/agent/audit-summary.json` / `coverage.json` / `evidence-summary.json` | 审核统计、覆盖与内容统计汇总 |

## 2. 课程内容

- 章节与题量（approved_v2）：

| 章 | 标题 | 节点 | 题目 | 题型 |
|---|---|---:|---:|---|
| ag-c01 | AI Agent 概论 | 5 | 16 | single 8 / multiple 6 / short 2 |
| ag-c02 | 大模型基础 | 5 | 15 | single 8 / short 4 / multiple 3 |
| ag-c03 | 工具调用 | 6 | 18 | single 10 / multiple 5 / short 3 |
| ag-c04 | 推理与规划 | 5 | 15 | single 8 / multiple 3 / short 3 / fill 1 |
| ag-c05 | 记忆与上下文管理 | 5 | 15 | single 8 / multiple 4 / short 3 |
| ag-c06 | Agent 架构与工作流 | 6 | 18 | single 10 / multiple 4 / short 4 |
| ag-c07 | 协议与生态 | 5 | 16 | single 8 / multiple 3 / short 3 / fill 2 |
| ag-c08 | 评估与可观测性 | 5 | 15 | single 8 / multiple 4 / short 2 / fill 1 |
| ag-c09 | 安全、伦理与部署 | 6 | 18 | single 10 / multiple 4 / short 3 / fill 1 |
| 合计 | — | 48 | 146 | single 78 / multiple 36 / short 27 / fill 5 |

- 内容口径：L1 为"定义 + 直观解释 + 日常小例子"，L2 为"机制/流程/推导 + 工程权衡 + 至少一个常见误区"；
  L3 实践节点（ag-c09-n06）按"本地 mock 工具搭最小循环 + 真实轨迹 + 可复核评估"组织。
- 通用原理与具体实现分离：MCP 节点按 **2025-06-18 版规范概念**描述 Host/Client/Server 与
  工具/资源/提示三类能力，并明确"实现细节以规范原文为准"；框架/生态节点只做能力类别与选型维度对比，
  统一注明"以官方文档当前版本为准"；A2A 类协议只做概念级说明，不虚构版本号/标准编号/条款。
- 来源与许可（课程 sources，全部命中 outline 登记；节点 sourceRefs 全部命中课程 sources）：
  HF Agents Course（Apache-2.0，authorized）、Anthropic《Building Effective Agents》（reference_only，
  只参考概念分类）、d2l（CC BY-SA 4.0，cc）、ReAct 论文 arXiv:2210.03629（CC BY 4.0，cc，正文注明作者与编号）、
  MCP Specification 2025-06-18（Apache-2.0 规范 / CC-BY-4.0 文档，authorized）。全部正文为原创转述，
  未复制厂商文档/博客/教材原文；未使用任何真实攻击 payload、线上部署或压测数据。
- 红线自查：正文与题目中无编造的线上部署/攻击演示/付费压测/模型能力数字；示例均为本地 mock/小数据。

## 3. 题目建设与审核

### 3.1 建设规模与构成
- 计划 150 题（48 叶 × 3 + 6 个重点节点各 +1），按章节内位置轮换题型，保证每叶 ≥2 种题型。
- 实际候选 **179 题** = 基础 150 + 补题 25 + 二次补题 4（补题仅用于填补 fill 被拒造成的节点缺口）。
- 所有候选先经 production `backend.xueya.question_audit.structural_check` 本地预检（179/179 通过）后才进入真实审核；
  预检阶段修复过 1 处 explanation 禁用词与 1 处题干过短问题；另修复过 id 分配缺陷（详见第 6 节）。

### 3.2 审核流水线（真实 API）
1. `python -m scripts.r4.agent_audit --batch-size 2 --workers 2 --files 3`：每批 3 题一个文件、
   文件内 batch-size 2，隔离 `--out backend/xueya/data/redesign/audit/audit-v2-agent-r4-<name>.json`，
   并行文件不共享 audit-v2-latest.json；state 可恢复、失败文件单独记录。
2. 首轮 150 题：approved 121 / rejected 29（fill 27、short 1、multiple 1）。
3. 补题：针对 25 个因 fill 被拒而不足 3 题的节点，新增 25 道 multiple/short → 补题 approved 21 / rejected 4。
4. 二次补题：4 个仍缺口的节点改用 4 道 multiple（该题型本轮 36/37 通过）→ **4/4 approved**。
5. 合并：`scripts.r4.agent_audit --merge` → audit-v2-agent-r4-final.json（179 条，每 id 取最新记录）。

### 3.3 被拒题与已知审核口径问题（如实记录，未绕过）
- 33 道 rejected：fill 27、short 5、multiple 1；失败原因头部统计 independent 33、semantic 3。
- fill 被拒的两类主因：
  1) 独立求解模型认为同义表述均可（"路由/路由模式/分类路由"、"摘要/概括/压缩"）→ `unique=false`/`ambiguities` → ambiguous → 拒；
  2) 模型把多个可接受表述以**数组**写入 `finalAnswer`（如 ["只读","只读查询"]），而共享 fill 匹配器只接受字符串或
     与 answer 数组逐项比较，导致 mismatch → 拒。
- short 被拒主因：开放题被求解模型标注"无唯一标准答案/口径未定义"→ ambiguous → 拒（semantic 复核本身为 consistent）；
  multiple 被拒 1 道为独立求解选项判断分歧。
- 处理：**未改共享脚本、未手写 approved、未把 rejected 放进 questions**；缺口用已证明高通过率的 multiple/short 补齐；
  被拒题连同 failureReasons 全部保留在 `quarantinedQuestions` 中可复查。
- 结论：qa-v2 门禁未被降级；但本课程最终题集中 fill 仅 5 道，这是这轮新审核模型口径与共享 fill 匹配器共同造成的
  客观结果；若后续调整 fill 接受规则，可用 .tmp/r4-agent/questions-all.json 中 27 道被拒 fill 重新送审。

### 3.4 覆盖
- 48/48 叶节点 ≥3 道 approved_v2（46 节点 3 道、2 节点 4 道），每节点 ≥2 种题型；
- 课程 JSON 顶层 `questions` 与各章 `questions` 的 id 顺序完全一致（146 条，构建与 sync 两次校验）；
- 每题 review.status=approved_v2，带 audit 证据（auditVersion/contentHash/verdict/model/failureReasons/auditedAt）。

## 4. Token / API 用量（来源 .tmp/ai-content/calls.jsonl，按 purpose 过滤本任务）

| 阶段 | 计费调用 | prompt | completion | total | list_cost | Go allowance |
|---|---:|---:|---:|---:|---:|---:|
| 审核（qa2:*:ag-*） | 246 | 148,496 | 60,194 | **208,690** | 0.0583908 | 0.03503448 |
| 正文/题目生成 | 0（离线原创撰写） | 0 | 0 | 0 | 0 | 0 |

- 模型：**deepseek-v4.1-flash**（OpenCode Go；生成与审核统一，未使用 mimo 文本模型）。
- 计费：provider 返回 `cost=0`（Go 订阅额度覆盖），账本记录真实 `billing.list_cost=0.0583908` 与
  `billing.allowance=0.03503448`；**不写 unknown、不虚构金额**。
- 期间经历 MiMo 402 余额阻断（约 17:25）：已按要求暂停全部真实调用、保存 checkpoint、改为离线撰写；
  MiMo 恢复前未产生任何成功计费调用（本任务 MiMo 调用为 0）。证据：.tmp/r4-agent/progress.json、
  .tmp/r4-agent/logs/gen-content.log。

## 5. 自有 DB 副本发布验证

命令序列（全部真实执行，证据 `R4_证据/agent/verify-final.json|txt`）：
```
python -m scripts.r4.agent_verify --fresh
  ├─ copy .tmp/delivery/db/workspace.sqlite -> .tmp/r4-agent/db/workspace.sqlite
  │  sha256=bcb1146298d2f03df1aa0e30e98cf869348991b5105facd9af0a4cdced57a245
  ├─ scripts.import_course_incremental --apply
  │  courseCreated=true, nodesCreated=57(9章+48叶), questionsInserted=146, sourcesAdded=5, conflicts=0
  ├─ scripts.apply_question_audit --report audit-v2-agent-r4-final.json --apply --update-source
  │  approved=146, rejected=0, dbVersionUpdated=146, sourceUpdated=146
  ├─ scripts.r4.agent_build_course --stage sync   （顶层/章节 questions 对齐）
  ├─ scripts.import_course_incremental --verify-only
  └─ 自定义 SQL 校验 + 证据落盘
```
关键结果：
- verify-only：`{"courseId":"course-ai-agent","gate":"qa-v2.0","leaves":48,"covered":48,"gaps":{}}`（exit 0）
- gate=qa-v2.0；chapters=9；leaves=48；gaps={}；singleTypeNodes={}；emptyContentNodes=[]
- publishedForCourse=146 = fileApproved=146；publishedMissingFromFile=[]；fileApprovedNotPublished=[]
- published 总数 1006 → 1152（**+146，与批准数精确一致**）；questions 1187→1333；questionVersions +292；
  attempts 331 不变；其它课程已发布数不变；question_audits 新增 146 条（ag-* 课程题审核行）
- 证据：`R4_证据/agent/verify-final.txt` 中 `ok=True`

## 6. 未完成 / 风险 / 已知限制

1. **未在共享 delivery DB 执行**：按任务卡只使用 .tmp/r4-agent/db 副本；集成需 lead 在最新 delivery DB 上执行（第 7 节）。
2. **fill 占比低**（5/146）：原因见 3.3；若后续允许 fill 多表述匹配，可重审 27 道隔离 fill 提升题型比例。
3. **short 5 道被拒**（全部为开放题被判 ambiguous），其中 4 个缺口已用 multiple 补足；被拒题保留在 quarantinedQuestions。
4. 期间发现并已修复的自有脚本缺陷：预检 id 分配公式错误（曾产生重复 id、导致首轮 2 个探针批次作废）、
   audit 报告命名重复前缀、verify 基线比较时 course_id=None 键在 JSON 往返后不一致。修复后已重跑并全绿；
   作废的探针报告已删除，未进入最终统计。
5. 未做前端课程卡/星轨 UI 截图与浏览器验收（不在本任务卡范围，R3 另行负责）；未 commit（按要求）。
6. 课程 JSON 中 `quarantinedQuestions` 为历史证据保留，不会导入 DB；导入脚本只消费 approved_v2。

## 7. lead 集成步骤（在共享 delivery DB 上，需先协调并行 Agent）

```powershell
cd C:\Users\24210\Desktop\web
# 0) 备份交付库
New-Item -ItemType Directory -Force -Path .tmp\delivery\db\backup-r4-agent | Out-Null
Copy-Item .tmp\delivery\db\workspace.sqlite .tmp\delivery\db\backup-r4-agent\workspace.sqlite
# 1) 增量导入课程（创建 9 章 48 节点 + 146 题 + 5 来源；不删历史）
.\.venv\Scripts\python.exe -m scripts.import_course_incremental --course-file backend\xueya\data\redesign\courses\ai-agent.json --data-dir .tmp\delivery\db --apply
# 2) 应用 qa-v2 审核并发布（写入 audit/发布记录，source 回写审核证据）
.\.venv\Scripts\python.exe -m scripts.apply_question_audit --report backend\xueya\data\redesign\audit\audit-v2-agent-r4-final.json --source backend\xueya\data\redesign\courses\ai-agent.json --data-dir .tmp\delivery\db --apply --update-source
# 3) 顶层/章节 questions 再对齐（--update-source 只改顶层）
.\.venv\Scripts\python.exe -m scripts.r4.agent_build_course --stage sync
# 4) 验收：应输出 9 章 48 叶、covered 48、gaps {}
.\.venv\Scripts\python.exe -m scripts.import_course_incremental --course-file backend\xueya\data\redesign\courses\ai-agent.json --data-dir .tmp\delivery\db --verify-only
```
预期：published 总数 +146（相对集成前基线），其它课程发布数不变，attempts 不变；
课程在 catalog 中可见（visibility=public、status=published）。若集成时 delivery DB 已被其他 Agent 继续更新，
验收看"相对基线 +146 且 gaps 为空"而非固定总数。
