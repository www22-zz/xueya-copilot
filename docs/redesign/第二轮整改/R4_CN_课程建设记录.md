# R4 计算机网络课程内容与题目建设记录（CN / task-4）

日期：2026-12-13（Asia/Shanghai）　分支：remediation/r1-r6-20261213　未 commit / 未切分支 / 未 push
范围：仅本人写作用域（backend/xueya/data/redesign/courses/computer-network.json、scripts/r4/cn_*.py、
backend/xueya/data/redesign/audit/audit-v2-cn-r4-*.json、本记录与 R4_证据/cn/、.tmp/r4-cn/）。
未修改 delivery DB、其他课程、backend 代码、frontend、tests、共享脚本。

## 0. 结论摘要

1. 课程结构已对齐 outline：computer-network.json 由 R1 的 6 章 36 节点扩为 **10 章 52 节点**（L1 15 / L2 34 / L3 3），章节/节点 id 与 docs/redesign/第二轮整改/课程大纲/courses/04-computer-network.json 完全一致；52 个节点 contentL1/contentL2 **全部非空**（L1 平均 246 字、最短 117 字；L2 平均 695 字、最短 415 字），均含 example / misconceptions / goals。补齐缺章：介质访问控制与局域网（ALOHA/CSMA/CD/CSMA/CA/VLAN/STP）、广域网与链路层设备（PPP/HDLC/网桥/STP）、路由协议与组播、组帧、海明码、移动 IP、网络安全基础；深化性能计算、滑动窗口、TCP 拥塞控制（快重传/快恢复）、子网/CIDR/路由聚合。
2. 题目：课程 JSON 现含 **205 道 approved_v2 题** = 旧 93 道 R1 已批准题（仅重映射节点归属，内容/版本不变）+ 本次新增 **112 道**（全部经真实 qa-v2 审核通过）。题型：单选 133 / 多选 15 / 填空 48 / 简答计算 9；**52/52 叶节点 ≥3 道已批准题且每节点 ≥2 种题型**（本批 0 缺口）。38 道被拒新题全部隔离在 quarantinedQuestions（另含 15 道 R1 被拒旧题），不发布。
3. 自有 DB 副本全链路验证通过：迁移前基线 36 叶 / 24 覆盖 / 12 缺口（见 R4_证据/cn/coverage-before-import.json）→ 迁移+导入+发布后 **52 叶 / 52 覆盖 / gaps={} / 每叶 ≥3 / 题型混合**；gate=qa-v2.0；published 总数 894 → 1006（+112，恰为本批通过题数）；questions/versions 仅 +112/+224（旧题**未重审、未造新版本**）；attempts 不变 331。证据 R4_证据/cn/verify-final.json（ok=true）。
4. 幂等迁移脚本：新增 tracked scripts/r4/cn_outline_migration.py（默认 dry-run，--apply 前自动备份到 .tmp/r4-cn/backup-pre-migration.sqlite，输出旧→新 manifest 与迁移前后 coverage）。36 个旧叶节点全部有唯一映射（29 个新目标，存在多对一）；旧叶在确认无任何 question_knowledge/resource_links/knowledge_relations 引用后被删除；旧章 cn-c01..c06 被新结构复用仅更新不删除；绝不删除/改写 questions/question_versions/question_publications/attempts。
5. 真实 API：**246 次计费调用**（mimo-v2.6-flash 生成 + mimo-v2.6-pro 审核），prompt 377,492 / completion 195,349 / 合计 **572,841 tokens**；金额供应商未返回 = **unknown**。审核 150 道新题（含修复/补题重审）：**approved 112 / rejected 38**（74.7%）。

## 1. 交付物与文件清单

| 文件 | 说明 |
|---|---|
| backend/xueya/data/redesign/courses/computer-network.json | 10 章 52 节点课程 + 205 approved_v2 题 + 53 隔离题 + outline 来源 7 条 |
| scripts/r4/cn_common.py | 共享配置：outline/课程路径、旧→新节点映射、id 分配、任务解析 |
| scripts/r4/cn_plan.py | 题量/题型建设计划（.tmp/r4-cn/plan.json） |
| scripts/r4/cn_gen_content.py | 52 节点 L1/L2 正文真实 API 生成（分批 6 节点、可 --repair-weak 续作） |
| scripts/r4/cn_content_manual.py | 12 个被供应商截断节点的人工撰写正文（原始截断响应在 .tmp/ai-content/cache） |
| scripts/r4/cn_gen_questions.py | 108 道模型题分批生成 + 本地结构预检 + 批次候选文件 |
| scripts/r4/cn_authored.py | 4 道人工计算题（含 verification 参数化验证块：subnet / rtt_ms） |
| scripts/r4/cn_authored_supplement.py | 18 道人工补题（覆盖最后缺口/题型混合，过审 18/18 有效） |
| scripts/r4/cn_supplement.py | 缺口节点补题生成与分批审核 |
| scripts/r4/cn_audit.py | 分批审核调度（并行文件、隔离 --out 报告） |
| scripts/r4/cn_repair.py | 合并报告 + 被拒题定向修复 + 分块重审 |
| scripts/r4/cn_build_course.py | 课程 JSON 组装（candidate/final 两阶段、报告落 review/audit、隔离被拒题） |
| scripts/r4/cn_outline_migration.py | **幂等节点迁移**（旧 36 叶→outline 52 节点；metadata 回填；manifest） |
| scripts/r4/cn_verify.py | 自有 DB 副本端到端验证（复制→迁移→增量导入→发布→再迁移→verify-only→自定义校验） |
| scripts/r4/cn_evidence.py | token 用量与审核统计证据生成 |
| backend/xueya/data/redesign/audit/audit-v2-cn-r4-*.json | 18 个批次报告 + authored + 4 个补题批次 + 8 个修复批次 + 最终汇总 audit-v2-cn-r4-final.json |
| docs/redesign/第二轮整改/R4_证据/cn/ | verify-final.json/txt、usage.json、audit-summary.json、coverage-before-import.json、迁移 manifest（apply + dry-run）、migration-dry-run.txt |

## 2. 课程内容

- 章节（题数）：c01 网络体系结构与性能 24；c02 物理层 21；c03 数据链路层基础 27；c04 介质访问控制与局域网 21；c05 广域网与链路层设备 9；c06 网络层与 IPv4 29；c07 路由协议与组播 15；c08 传输层 23；c09 应用层 23；c10 网络安全基础（通用扩展）13。
- L1/L2 覆盖：52 节点 contentL1 全部 ≥117 字、contentL2 全部 ≥415 字；example/misconceptions/goals 全非空。重点节点（性能指标、滑动窗口、TCP 拥塞控制、CSMA/CD、子网/CIDR、路由算法、应用层综合分析、传输层综合计算）含公式、分步推导、数值示例与常见误区。
- 来源：课程 sources 改用 outline 登记来源（2027 408 官方大纲 reference_only、Kurose 站点、CNP3、RFC 791、Stanford CS144、IETF TLP 等），节点 sourceRefs 全部命中 outline 来源 id；正文为原创撰写/原创 AI 转述，不复制教材/课件/真题正文。
- 说明：12 个节点正文因 MiMo flash 接口多次返回**截断 JSON**（finish_reason=stop 但内容半句截断，缓存原始响应可查）改由本人直接撰写（scripts/r4/cn_content_manual.py），不影响原创性与审核口径；这些节点 L1 偏短（117–180 字）但仍为“定义+直观解释”，L2 400+ 字含原理与误区。

## 3. 题目建设与审核

### 3.1 题量/题型/覆盖
- 课程 JSON：205 题（旧 93 + 新 112），单 133 / 多 15 / 填 48 / 简 9。408 范围标注按 outline chapter exam408，课程题不宣称等同 408 真题。
- 每叶节点 approved 数：最少 3、最多 11；**每节点 ≥2 种题型**；综合/计算题以 short 承载（每小问 reference+分值，分值和 10），包括：滑动窗口综合、CSMA/CD 最小帧长、子网等分与聚合（带程序验证）、TCP 拥塞控制快重传/快恢复、传输层利用率、应用层一次访问协议链路。
- 4 道人工计算题带 verification 参数化验证块（backend/xueya/exam_verifiers.py 的 subnet/rtt_ms solver），审核时走 programVerified 路径；其余可计算题按“题干写明取整/近似约定”处理。

### 3.2 审核流水线（真实 API）
1. 小批生成：每批 6 题（.tmp/r4-cn/batches/batch-01..18.json），生成后先跑 backend.xueya.question_audit.structural_check 本地预检，结构不过不进入审核。
2. 审核：python -m scripts.audit_questions_v2 --source custom --file <batch> --batch-size 3 --workers 2 --out backend/xueya/data/redesign/audit/audit-v2-cn-r4-<batch>.json（隔离 --out，避免与其他 Agent 竞争 latest）。
3. 首轮：108 题 → approved 80 / rejected 28；被拒题按 failureReasons 定向修复一轮（scripts/r4/cn_repair.py，47 题修复）→ 新增通过；仍有缺口用补题生成（20 题，通过 12）+ 人工补题 18 道全过 → 合计新增通过 112。
4. 合并报告：audit-v2-cn-r4-final.json（每个题目取最新记录，含批次/修复/补题来源清单；rulesVersion=rules-2026-12-13、model=mimo-v2.6-pro）。逐题保留 structural/deterministic/independent/semantic/failureReasons。
5. 未通过题：38 道新题写入 quarantinedQuestions（含失败原因、不发布）；15 道 R1 被拒旧题同样只做历史保留，不进入 questions。
- 审核统计（final 报告 150 条记录）：approved 112 / rejected 38；分题型 pass：fill 48/72、single 42/52、multiple 13/15、short 9/11。
- 已知审核口径问题（如实记录，未绕过）：部分被拒题是**独立求解模型自身算错或误判**（如 CRC 模 2 除法、时延相加、多选选项判断），semantic 复核虽指出“independent 错误”，但门禁仍按不一致拒绝（如 cn-c03-n01-q1、cn-c09-n06-q1）。这些题未强行发布，仅隔离；后续可由人工复核后重走审核。

## 4. Token / API 用量（purpose 前缀统计，来源 .tmp/ai-content/calls.jsonl）

| purpose | 计费调用 | prompt | completion | total |
|---|---:|---:|---:|---:|
| r4cn:content:*（正文生成） | 14 | 12,915 | 48,469 | 61,384 |
| r4cn:qgen:*（题目生成） | 19 | 58,393 | 44,071 | 102,464 |
| r4cn:qrepair:*（定向修题） | 16 | 74,638 | 19,755 | 94,393 |
| qa2:*（含本课程新题 id 的 solve/review 审核） | 197 | 231,546 | 83,054 | 314,600 |
| **合计** | **246** | **377,492** | **195,349** | **572,841** |

模型：mimo-v2.6-flash（生成，.env 的 MIMO_MODEL）、mimo-v2.6-pro（审核，脚本固定 STRONG_MODEL）。缓存命中 1 次（不计费）。**金额：供应商未返回 = unknown**。缓存目录 .tmp/ai-content/cache、.tmp/qa-audit/cache 按内容/模型/规则版本键控。
另：正文生成阶段有 1 次 AI_CALL_FAILED:AI_EMPTY_OR_TRUNCATED:length（截断）与若干 partial 返回，均通过续作/人工补写消化，未无界重试。

## 5. 节点迁移（旧 36 叶 → outline 52 节点）

- 脚本：scripts/r4/cn_outline_migration.py（tracked、幂等）。默认 dry-run；--apply 前自动把 DB 复制到 .tmp/r4-cn/backup-pre-migration.sqlite。
- 映射：旧 36 叶 → 29 个新节点（多对一，全部有唯一映射，无遗留；manifest mapping 字段）。示例：cn-c01-n2/n3→cn-c01-n04、cn-c03-n2/n3/n4→cn-c03-n05、cn-c02-n5→cn-c04-n01、cn-c04-n5/cn-c06-n4→cn-c06-n05。
- 处理内容（apply 全场）：question_knowledge 294 行（**所有版本**，不只 current）、resource_links 72 行、knowledge_relations from/to 各 29 行；关系唯一约束冲突去重 1 行；旧节点 topic/sourceRef 等元数据直接 SQL 迁移（versionTopics 108、versionSourceRefs 108）；**元数据回填**（R1 apply 已知瑕疵导致 186 个旧题版本 course_id/topic 为空）：courseId 186、topic 186，另 phase B 按知识节点回填 3 个新题版本的 courseId；不重建任何版本、不改 content_hash、不动 publication。
- 删除旧叶前逐节点校验 question_knowledge/resource_links/knowledge_relations 均 0 引用，否则报错不删；旧章 cn-c01..c06 被复用（仅 import_course_incremental 更新标题/摘要/顺序），新章 c07–c10 正常新增。
- 迁移前后 coverage：迁移前（R1 6 章口径，coverage-before-import.json）= 36 叶 / 24 覆盖 / 12 缺口（cn-c06-n6 0 题等）；迁移+导入+发布后 manifest after = 52 叶 / 52 覆盖 / gaps={} / 每叶≥3。manifest 路径：.tmp/r4-cn/cn-node-migration-manifest.json（证据副本 R4_证据/cn/cn-node-migration-manifest.json）；dry-run 输出：R4_证据/cn/migration-dry-run.txt（.tmp/r4-cn/manifest-dryrun.json，status=dry-run，deletedNodes=36）。
- 顺序注意（重要）：**必须先迁移再增量导入**。因为 schema 对 knowledge_nodes 有 UNIQUE(course_id,parent_id,title)，旧叶标题与新 outline 节点标题重复，若先 import 会触发 unique 约束；迁移先清掉旧叶后 import 正常。最终验证顺序见第 6 节。
- 迁移不删除/不改写 questions / question_versions / question_publications / attempts（验证证据：questions 1075→1187 = +112 新题、versions 2375→2599 = +112×2 新题版本、attempts 331→331）。

## 6. 自有 DB 副本验证（命令与结果）

验证库：.tmp/r4-cn/db/workspace.sqlite（从 .tmp/delivery/db/workspace.sqlite 复制，**未触碰交付库**）。

~~~powershell
# 0) 新鲜副本
Copy-Item .tmp\delivery\db\workspace.sqlite .tmp\r4-cn\db\workspace.sqlite -Force
# 1) 迁移（pre-import：重映射旧题引用 + 删除旧叶 + 元数据回填；自动备份）
.venv\Scripts\python.exe -m scripts.r4.cn_outline_migration --data-dir .tmp\r4-cn\db --apply --allow-missing-targets
# 2) 增量导入（建 10 章/52 节点，插入 112 道已批准新题；旧题 93 道 id 冲突自动跳过，不覆盖）
.venv\Scripts\python.exe -m scripts.import_course_incremental --course-file backend\xueya\data\redesign\courses\computer-network.json --data-dir .tmp\r4-cn\db --apply
# 3) 发布本批通过题（报告仅含 R4 新题，旧题不重审、不造版本）
.venv\Scripts\python.exe -m scripts.apply_question_audit --report .tmp\r4-cn\audit-report-new-only.json --source backend\xueya\data\redesign\courses\computer-network.json --data-dir .tmp\r4-cn\db --apply
# 4) 迁移一次刷新 coverage（already-migrated-refreshed，幂等）
.venv\Scripts\python.exe -m scripts.r4.cn_outline_migration --data-dir .tmp\r4-cn\db --apply
# 5) 每叶覆盖（lead 工具）
.venv\Scripts\python.exe -m scripts.import_course_incremental --course-file backend\xueya\data\redesign\courses\computer-network.json --data-dir .tmp\r4-cn\db --verify-only
~~~

关键输出：
- verify-only：{"courseId":"course-computer-network","gate":"qa-v2.0","leaves":52,"covered":52,"gaps":{}}（exit 0）。
- import：nodesCreated 56、nodesUpdated 6、questionsInserted 112、skippedExisting 93、questionConflicts 93（旧题 topic 元数据不同 → 冲突跳过，符合预期）。
- apply：report 112、approved 112、dbVersionUpdated 112。
- 自定义校验（scripts/r4/cn_verify.py，R4_证据/cn/verify-final.json）：gate=qa-v2.0；chapters=10；leaves=52；gaps={}；singleTypeNodes={}；unexpectedLeafIds=[]；published 894→1006（+112 = 报告通过题全部发布）；reportApprovedPublished=112；attempts 不变。
- 一键复现：.venv\Scripts\python.exe -m scripts.r4.cn_verify --fresh（已通过，ok=true）。

## 7. Lead 集成步骤（在交付库复现，建议顺序）

1. 审核报告：使用 backend/xueya/data/redesign/audit/audit-v2-cn-r4-final.json（150 条记录，只含本批新题，不含旧题记录，可直接作为 --report）。
2. 备份交付 DB 后，按第 6 节步骤 1→2→3→4；step 3 的 --report 可直接用 final 报告（不含旧题记录），--source 用课程 JSON。
3. 以上脚本已 tracked 且幂等：scripts/r4/cn_outline_migration.py 可重复执行（第二次为 already-migrated-refreshed，只做元数据回填并刷新 coverage）。
4. 课程 JSON 已含最终 review/audit 证据，可直接作为权威源；apply_question_audit --update-source 不必再跑（本批 source 已带证据，且 sourceUpdated=0）。
5. 若交付库中旧 CN 题 current version 的 course_id 为空（R1 apply 已知瑕疵），迁移脚本会按知识节点回填（186+3 行），否则 verify-only 会把旧题统计为 0。
6. 交付前建议对交付库再跑一次 verify-only 确认 gaps={}；本次记录以自有副本验证为准。

## 8. 未完成 / 风险 / 说明

- **未 commit**（按任务要求），改动均为工作区文件。
- 38 道新题被 v2 审核拒绝，已隔离未发布；其中部分为独立求解模型自身错误（见 3.2），如需抢救须人工复核后重审（本批未做，避免降低门禁严肃性）。
- 12 个节点正文为人工撰写（供应商截断），L1 字数偏短（117–180 字），属于“定义+直观解释”下限但非空有实质；如需与其余节点等长可后续扩写（不影响本次验收口径）。
- 本批题目为课程练习题，**不宣称 408 真题/考频**；408 资格需按 R4 流程另行审校。
- 审核金额供应商未返回 = unknown；未做金额估算。
- 未跑 python -m pytest（写作用域不含 tests；本次改动为数据/脚本，不影响后端测试）。DB 验证仅使用自有副本。
- 交付库在本次会话期间被其他 Agent 更新（基线 published 634→894 漂移），因此记录中的绝对数字以最终一次验证为准，增量关系（+112）不受影响。
