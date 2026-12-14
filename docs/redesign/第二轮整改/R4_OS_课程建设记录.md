# R4 操作系统课程内容与题目建设记录

- 任务卡：task-3（R4 操作系统课程内容与题目建设，P1）
- 执行 Agent：r4-os-content；日期：2026-12-13（Asia/Shanghai）
- 分支：remediation/r1-r6-20261213（`未 commit、未切分支、未 push`）
- 范围：仅隔离开发环境与本任务写作用域；未修改 .env / backend 代码 / frontend / tests / 共享 scripts / .tmp/delivery/db
- 课程：操作系统（408），大纲依据 `docs/redesign/第二轮整改/课程大纲/courses/03-operating-system.json`（2026.12-r4.1，10 章 55 节点）

## 1. 结论摘要

| 项目 | 结果 |
|---|---|
| 课程 JSON | `backend/xueya/data/redesign/courses/operating-system.json`：10 章 / 55 叶节点 / 211 题 |
| 章节与节点对齐 | 与 outline 完全一致：10 章、55 节点、节点 ID 为 outline ID（os-c01-n01 … os-c10-n04） |
| L1/L2 内容 | 55/55 节点非空：L1 平均 119 字（最短 87），L2 平均 286 字（最短 220）；goals/example/misconceptions 覆盖 55/55 |
| 题目 | 98 道 R1 已审核通过题（approved_v2 复用、按题面重映射）+ 113 道 R4 新增题（`113/113 通过 qa-v2.0 审核`） |
| 题型 | single 120 / multiple 13 / fill 53 / short 25；55/55 叶节点均 ≥2 种题型，无清一色单选 |
| 每叶节点题量 | 最少 3 道、最多 7 道（DB 副本按发布门禁统计，全部 ≥3） |
| 真实 API 审核 | mimo-v2.6-pro，184 次调用（92 solve + 92 review）；prompt 153,671 / completion 61,852 / total `215,523 tokens`；金额 unknown（供应商未返回价格） |
| DB 副本验证 | 迁移后 verify-only：gate=qa-v2.0、graph 节点 65（10 章 + 55 叶）、leaves=55、published=211、gaps 空；import_course_incremental --verify-only：leaves=55、covered=55、gaps={} |
| 旧节点迁移 | 36 个 R1 旧叶节点 → 映射到 outline 节点后删除（0 个保留）；旧题 304 个历史版本行全部保留；无孤儿引用 |

> 说明（诚实记录）：本批题目由本子 Agent 在结构化数据脚本中`直接原创撰写`（未使用生成 API 批量生成）；所有新增题目的`独立审核`均走真实 MiMo API（`scripts/audit_questions_v2.py`，mimo-v2.6-pro，qa-v2.0）。内容参考仅限 outline 登记来源的章节组织，未复制教材/课件/真题正文。

## 2. 课程 JSON 改动

文件：`backend/xueya/data/redesign/courses/operating-system.json`（Git 跟踪，工作区已修改，未 commit）。

- 顶层结构：`course`（id=course-operating-system、name=操作系统、platform_course、public/published、description 更新为 10 章）、`outline`（id/version/chapters/nodes）、`sources`（outline 来源登记 5 条：src-408-syllabus-2027 reference_only、src-ostep reference_only、src-mit-6-s081 cc、src-mit-6-828 cc、src-408-eze-index index_only）、`chapters`、`questions`、`auditSummary`、`rejectedCandidates`、`generatedBy`、`verifier`。
- 55 个节点均填写：`level/kind/recommendedTypes/scope/summary/goals/contentL1/contentL2/example/misconceptions/difficulty/sourceRefs`。L1 为定义+直观例子，L2 为原理/推导/公式/计算约定/常见误区，L3 练习以“L3 练习：…”写入实践类节点的 L2 末段（未虚构实验环境）。
- 408 标注：章节级 `exam408` 按 outline 原样保留；第 1–9 章 scope=408，第 10 章 scope=通用（综合与系统工程，exam408.covered=false）。课程题不宣称等同 408 真题。
- 旧题复用：98 道 R1 approved_v2 题保持 prompt/options/answer/explanation/parts 不变（contentHash 不受节点归属影响），仅将 `nodeIds` 重映射到 outline 节点；修改后仍为 approved_v2 并保留原 audit 记录。
- 9 处逐题归属修正（旧节点内混合多个新主题，按题面重新归属，已在迁移 manifest 中逐条列出）：

| 题号 | 新节点 | 理由 |
|---|---|---|
| os-c02-n1-q2 | os-c02-n02 | 题面问等待 I/O 的状态，属于状态转换 |
| os-c02-n1-q3 | os-c02-n02 | 题面问运行态转就绪态原因，属于状态转换 |
| os-c03-n1-q3 | os-c03-n03 | 题面问时间片轮转与优先级老化，属于交互式调度 |
| os-c03-n6-q2 | os-c03-n02 | 题面为 FCFS 带权周转计算，属于批处理调度算法 |
| os-c05-n6-q1 | os-c05-n02 | 题面问破坏哪个条件预防死锁，属于死锁预防 |
| os-c05-n6-q2 | os-c05-n04 | 题面问资源分配图环路判断，属于死锁检测 |
| os-c06-n2-q4 | os-c06-n03 | 题面问页大小固定目的，属于分页存储管理 |
| os-c06-n2-q5 | os-c06-n03 | 题面比较连续分配与分页碎片，属于分页存储管理 |
| os-c06-n3-q2 | os-c06-n03 | 题面为单级页表大小计算，属于分页存储管理 |

### 分章题量与题型

| 章 | 节点数 | 题量 | 类型分布 | R1 复用 | R4 新增 |
|---|---|---:|---|---:|---:|
| os-c01 操作系统概述 | 5 | 22 | single 14 / multiple 1 / fill 5 / short 2 | 15 | 7 |
| os-c02 进程与线程 | 6 | 27 | single 18 / multiple 2 / fill 5 / short 2 | 18 | 9 |
| os-c03 处理机调度 | 6 | 21 | single 11 / multiple 3 / fill 6 / short 1 | 11 | 10 |
| os-c04 同步与互斥 | 7 | 29 | single 20 / multiple 0 / fill 7 / short 2 | 18 | 11 |
| os-c05 死锁 | 4 | 19 | single 14 / multiple 1 / fill 3 / short 1 | 15 | 4 |
| os-c06 内存管理基础 | 6 | 27 | single 19 / multiple 1 / fill 6 / short 1 | 18 | 9 |
| os-c07 虚拟内存（新增章） | 5 | 15 | single 5 / multiple 0 / fill 5 / short 5 | 0 | 15 |
| os-c08 文件管理（新增章） | 6 | 18 | single 6 / multiple 2 / fill 6 / short 4 | 0 | 18 |
| os-c09 输入输出管理（新增章） | 6 | 18 | single 6 / multiple 3 / fill 6 / short 3 | 0 | 18 |
| os-c10 综合与系统工程（新增章） | 4 | 15 | single 7 / multiple 0 / fill 4 / short 4 | 3 | 12 |
| 合计 | 55 | 211 | single 120 / multiple 13 / fill 53 / short 25 | 98 | 113 |

### 深化过的“过浅”节点（新增 L2 与计算/综合题）

- 系统调用/中断：os-c01-n03 增加系统调用全流程、中断/异常分类、处理流程 short 题与 fill。
- 进程通信 IPC：os-c02-n05 增加管道/共享内存数据路径对比 short（含 fork 继承 fd 语义）。
- 调度与银行家：os-c03-n02/n06、os-c05-n03 增加 FCFS/SJF/SRTN 平均周转计算 short，银行家算法 Need/安全序列/请求判定 short（附 `banker_safety`/`banker_request` 参数化校验）。
- 内存管理计算：os-c06-n04/n06 增加 EAT、页表大小、地址转换 short（附 `address_split` 校验）。
- 虚拟内存：os-c07-n03/n05 增加 FIFO/LRU/OPT 缺页次数与 EAT 计算 short（附 `fifo_page` 校验）。
- 文件/IO 计算：os-c08-n02/n04/n05 增加索引查找、inode 寻址、位示图计算；os-c09-n01/n03/n05 增加 CPU 参与度、单双缓冲、磁盘调度（LOOK）计算 short。

## 3. 新增题目审核流水线（真实 API）

### 命令

```powershell
# 分批候选（每章一批，2–4 题/次模型调用，batch-size 2 workers 2）
.venv\Scripts\python.exe -m scripts.audit_questions_v2 --source custom --file .tmp\r4-os\candidates\os-c01.json --batch-size 2 --workers 2 --out backend\xueya\data\redesign\audit\audit-v2-os-r4-c01.json
# … c02–c10 …
# rejected 定向重审（缓存复用已通过部分；新内容重新调用）
.venv\Scripts\python.exe -m scripts.audit_questions_v2 --source custom --file .tmp\r4-os\candidates\rerun-01.json --batch-size 2 --workers 2 --out backend\xueya\data\redesign\audit\audit-v2-os-r4-rerun-01.json
# 合并为最终报告（apply 可直接使用）
.venv\Scripts\python.exe -m scripts.r4.os_merge_audit_reports
```

### 批次结果（14 个审核报告，全部保留）

| 批次 | 题数 | approved | rejected |
|---|---:|---:|---:|
| c01–c10 首轮（10 批） | 113 | 57 | 56 |
| rerun-01（修题后定向重审 56 题） | 56 | 48 | 8 |
| rerun-02（再修 8 题） | 8 | 4 | 4 |
| rerun-03（再修 4 题） | 4 | 3 | 1 |
| rerun-04（再修 1 题） | 1 | 1 | 0 |
| **最终汇总** | **113** | **113** | **0** |

最终报告：`backend/xueya/data/redesign/audit/audit-v2-os-r4-final.json`（total=113、approved=113、rejected=0）。

### 修题记录（按 failureReasons 实质修改，不是改判）

1. **填空答案读取缺陷（lead 修复共享审核代码，commit 9cadeeb）**：`independent_answer_matches` 对 fill 只读 finalAnswer，而模型把填空答案放在 `parts.*.answer`；修复后 fill 从 `parts` 回退比对。首轮 40+ 道 fill 因此被误拒，修复后定向重审通过。
2. **同义歧义**：把“利用率/使用率”“阻塞态/等待态”“上下文切换/调度”“存在位/有效位”“文件位置/偏移量”等会引发多解的填空，改写为唯一术语或“填 X 或 Y”的唯一可选形式（如 os-c01-n05、os-c02-n02、os-c03-n03、os-c07-n02、os-c08-n01、os-c08-n06）。
3. **题目数据/约定矛盾**：os-c08-n02-q2 原“1000 条记录 + 索引表恰好 1 块”条件自相矛盾，改为“索引表已常驻内存”求数据块访问次数；c08-n04-q3 明确 1024 进制且不含索引块；c09-n01-q3 明确 1MB=2^20 B、4KB=4096 B。
4. **算法定义歧义**：磁盘调度题由 SCAN 改为 LOOK（明确“到最远请求即反向、不计端点行程、不重复服务”），并在 p2 同步改述。
5. **开放/多解表述封闭化**：c07-n04-q3“列举两种措施”改为“抖动时的直接措施及原理”；c10-n03-q1 第（3）问改为“stdio 缓冲如何减少系统调用与哪两类开销”；c02-n06-q2 明确 fork 次数语义与“未使用 O_APPEND”。
6. **选项/答案索引歧义**：c02-n06-q1 解析补“正确答案是选项 C（4 个，0 基索引 2）”；c03-n05-q3 选项补“不考虑超线程”限定。
7. 其余为措辞级修题（如“整个进程”二选一、“僵尸/孤儿”二选一、MMU 只填缩写等），保证独立求解可得到唯一答案。

### 真实 API 用量（`.tmp/ai-content/calls.jsonl`，按新题 id 归属过滤，基线 31406 字节）

| 指标 | 数值 |
|---|---|
| 模型 | mimo-v2.6-pro（审核脚本固定 STRONG_MODEL） |
| 调用次数 | 184（solve 92 + review 92，均为非缓存新调用） |
| prompt tokens | 153,671 |
| completion tokens | 61,852 |
| 合计 tokens | **215,523** |
| 金额 | unknown（供应商响应未返回价格；未虚构金额） |

说明：同日另有其他 Agent 使用同一 API 日志与缓存；本统计只计入 purpose 中出现本批 113 个新题 id 的 `qa2:` 调用。证据：`docs/redesign/第二轮整改/R4_证据/os/os_audit_token_usage.json`。

## 4. 数据库副本迁移与发布验证（隔离，不触碰交付库）

全部操作在 `.tmp/r4-os/db/workspace.sqlite`（从 `.tmp/delivery/db/workspace.sqlite` 复制）上完成；迁移前备份 `.tmp/r4-os/backup-pre-migration.sqlite`。

### 命令顺序

```powershell
Copy-Item .tmp\delivery\db\workspace.sqlite .tmp\r4-os\db\workspace.sqlite -Force
# 1) dry-run：在临时副本上真实跑一遍迁移后删除副本，正式库不变
.venv\Scripts\python.exe -m scripts.r4.os_outline_migration --course-file backend\xueya\data\redesign\courses\operating-system.json --data-dir .tmp\r4-os\db --dry-run
# 2) apply：备份 → 重命名 6 个与新节点重名的旧节点标题 → import_course_incremental 建 4 新章/55 节点/113 新题 → 旧题全部版本 knowledge/resource_links/relations/topic/source_ref 迁移 → 删除 36 个旧叶节点
.venv\Scripts\python.exe -m scripts.r4.os_outline_migration --course-file backend\xueya\data\redesign\courses\operating-system.json --data-dir .tmp\r4-os\db --apply
# 3) 只对新题报告发布
.venv\Scripts\python.exe -m scripts.apply_question_audit --report backend\xueya\data\redesign\audit\audit-v2-os-r4-final.json --source backend\xueya\data\redesign\courses\operating-system.json --data-dir .tmp\r4-os\db --apply --update-source
# 4) 验证
.venv\Scripts\python.exe -m scripts.r4.os_outline_migration --course-file backend\xueya\data\redesign\courses\operating-system.json --data-dir .tmp\r4-os\db --verify-only
.venv\Scripts\python.exe -m scripts.import_course_incremental --course-file backend\xueya\data\redesign\courses\operating-system.json --data-dir .tmp\r4-os\db --verify-only
# 5) 重算课程 JSON（apply --update-source 只更新顶层 questions，重建章节副本与 auditSummary）
.venv\Scripts\python.exe -m scripts.r4.os_build_course --stamp-report backend\xueya\data\redesign\audit\audit-v2-os-r4-final.json
```

### 迁移结果（manifest：`docs/redesign/第二轮整改/R4_证据/os/os_outline_migration_manifest.json`）

- 节点映射：36 个旧叶 → outline 节点，**36 个删除、0 个保留**（无未映射节点）；旧章 os-c01…os-c06 被新结构复用，只更新不删除。
- 为满足 `knowledge_nodes UNIQUE(course_id,parent_id,title)`，迁移前把 6 个与新节点同标题的旧节点临时改名为“…（R1 旧节点）”：os-c01-n1、os-c01-n2、os-c03-n5、os-c04-n4、os-c05-n3、os-c05-n4；旧节点随后整体删除。
- 题目元数据迁移（**不新增 question version、不改 content_hash**，仅 SQL 元数据）：
  - question_knowledge 重映射 **304 行**（覆盖 108 道旧题的全部历史版本）→ 108 道题、topic 更新 304 行、source_ref 更新 108 行；
  - resource_links 迁移 72 行；knowledge_relations 更新 43 条、删除 17 条（合并节点产生的自环/重复边）；
  - mastery_evidence / syllabus_mappings 无旧引用（0 行）。
- 发布状态：迁移前 published 98 → 迁移后 98（旧发布全部保留）；新题经 apply 后 published 211。
- 旧题历史版本行保留 **304 行**；questions / question_versions / question_publications / attempts **未删除**。

### 验证输出

- `.tmp/r4-os/db` 的 `os_outline_migration --verify-only`（证据 `os_verify_only.json`）：gate=qa-v2.0、nodes=65、leaves=55、publishedTotal=211、gaps（<3 的叶节点）=空，退出码 0。
- `import_course_incremental --verify-only`（证据 `os_import_verify_only.json`）：`{"courseId":"course-operating-system","gate":"qa-v2.0","leaves":55,"covered":55,"gaps":{}}`，退出码 0。
- `apply_question_audit`（证据 `os_apply_audit_stdout.json`）：`{"dryRun":false,"report":113,"approved":113,"rejected":0,"sourceUpdated":113,"dbVersionUpdated":113}`（每道新题由 DB 元数据差异生成 version 2 后发布，符合门禁）。
- DB 直查（证据 `os_db_checks.json`）：graphNodes=65、chapters=10、leaves=55、旧节点 ID 仍存在=[]、publishedTotal=211、旧题版本行 304 保留、孤儿 question_knowledge/knowledge_relations/resource_links 均为 0。
- 迁移前后覆盖：迁移前按旧结构 36 叶、6 个叶节点 <3（与 lead 观测一致：os-c03-n2=2、os-c03-n3=0、os-c03-n4=2、os-c05-n2=1、os-c05-n4=2、os-c03-n6=1）；迁移+新题发布后 55 叶全部 ≥3、gaps 空。
- dry-run 输出：`os_migration_dryrun_stdout.json`（dryRun=true，方法为“在数据库临时副本上真实执行后删除副本，正式库未修改”）；正式 apply 输出：`os_migration_apply_stdout.json`。

### 关于 content_hash 的说明

本轮节点归属变化属于**元数据迁移**：不修改任何 question 的 prompt/options/answer/explanation/parts，不为旧题创建新版本、不触发重审；`question_versions.content_hash` 保持 R1 原值。R1 已记录的“content_hash 包含 subject/topic 等 metadata，元数据与源文件不一致”缺陷依然存在（本批未扩大其影响：publication gate 比对的是 DB 当前版本 hash，旧题发布记录未变）。新题由 apply 生成 version 2 并发布，是审核报告驱动的正常发布，不是节点迁移造成的。
## 5. 未完成项、阻塞与风险

- **无阻塞**。本批目标（OS 10 章 55 节点补全 + 每叶 ≥3 已审核题 + 类型混合 + 自有 DB 副本验证）已达成。
- 未完成（不属本任务卡或需 lead 统一集成）：
  1. 交付库 `.tmp/delivery/db` 的正式集成（本任务按要求只做自有副本；步骤见第 6 节）；
  2. 408 专用题库 OS 单选 200 / 综合 35 的扩充（R4 另一任务卡范围；本批未把课程题冒充 408 真题）；
  3. 课程 JSON 中 10 道 R1 已隔离旧题不进入发布池（DB 中仍为 quarantined，已随节点迁移保留历史，符合门禁）。
- 风险/注意事项：
  - 迁移脚本依赖 `scripts/import_course_incremental.py`（已在仓库，lead 维护）；如该工具行为变化需回归 `os_outline_migration`。
  - 旧题 `question_versions.topic` / `source_ref` 已用 SQL 迁移到新节点 ID，但 `content_hash` 仍按旧 metadata 计算（见上）；若未来做全量 hash 规范化，需要一次统一重算并重发。
  - 审核缓存与内容版本/模型绑定；如再改题面必须定向重审，不能复用旧 approved 结论。
  - 本记录的所有题量/通过数均来自实际审核报告与 DB 查询，未估算、未虚报。

## 6. Lead 集成步骤（交付库，tracked 脚本）

前置：确认交付库已备份（迁移脚本也会自动备份到 `--backup` 指定路径）。

```powershell
# 0) 建议先备份交付库
Copy-Item .tmp\delivery\db\workspace.sqlite .tmp\delivery\backup-r4-os-<date>.sqlite -Force

# 1) 迁移（内含 import_course_incremental：建 4 新章/55 节点/113 新题；随后旧节点元数据迁移+删除旧叶）
.venv\Scripts\python.exe -m scripts.r4.os_outline_migration --course-file backend\xueya\data\redesign\courses\operating-system.json --data-dir .tmp\delivery\db --backup .tmp\delivery\backup-r4-os-pre-migration.sqlite --manifest docs\redesign\第二轮整改\R4_证据\os\os_outline_migration_manifest.delivery.json --coverage-out docs\redesign\第二轮整改\R4_证据\os\os_migration_coverage.delivery.json --apply

# 2) 只对本批新题报告发布（不要拿旧报告对新 JSON 全量 apply）
.venv\Scripts\python.exe -m scripts.apply_question_audit --report backend\xueya\data\redesign\audit\audit-v2-os-r4-final.json --source backend\xueya\data\redesign\courses\operating-system.json --data-dir .tmp\delivery\db --apply --update-source

# 3) 双重验证（两个都必须 gaps 为空）
.venv\Scripts\python.exe -m scripts.r4.os_outline_migration --course-file backend\xueya\data\redesign\courses\operating-system.json --data-dir .tmp\delivery\db --verify-only
.venv\Scripts\python.exe -m scripts.import_course_incremental --course-file backend\xueya\data\redesign\courses\operating-system.json --data-dir .tmp\delivery\db --verify-only

# 4) 回写课程 JSON 的章节副本与 auditSummary（apply --update-source 只改顶层 questions）
.venv\Scripts\python.exe -m scripts.r4.os_build_course --stamp-report backend\xueya\data\redesign\audit\audit-v2-os-r4-final.json
```

- **不要**使用 `scripts/import_redesign_content.py --replace`（会删历史版本/发布记录）。
- **不要**把 R1 旧审核报告对新 JSON 全量 apply（旧题内容未变，报告只含本批新题 id）。
- 集成后验收阈值可复用 `scripts.import_course_incremental --verify-only`（`--min-per-leaf 3`）。
- 交付库集成后建议回归：catalog 课程图为 10 章 55 叶、任取叶节点 `/nodes/{id}` 题量 ≥3、题目全部 published。

## 7. 证据文件清单

目录：`docs/redesign/第二轮整改/R4_证据/os/`

| 文件 | 说明 |
|---|---|
| `os_outline_migration_manifest.json` | 正式 apply 的旧→新节点映射、9 处逐题修正、迁移统计、前后覆盖 |
| `os_migration_manifest.dryrun.json` | dry-run manifest（临时副本执行，正式库未改） |
| `os_migration_coverage.json` / `.dryrun.json` | 迁移前后逐叶覆盖 |
| `os_migration_dryrun_stdout.json` / `os_migration_apply_stdout.json` | dry-run 与 apply 的完整 stdout |
| `os_apply_audit_stdout.json` | apply_question_audit 发布结果 |
| `os_verify_only.json` | 迁移脚本 verify-only（gate/nodes/leaves/published/gaps） |
| `os_import_verify_only.json` | import_course_incremental verify-only（covered/gaps） |
| `os_db_checks.json` | DB 直查：旧节点清空、孤儿引用、版本行保留、发布总数 |
| `os_course_stats.json` | 课程 JSON 统计、API 用量、DB 验证汇总 |
| `os_node_coverage_and_types.json` | 55 叶节点逐节点：已发布数、题量、题型分布、R1/R4 来源 |
| `os_audit_token_usage.json` | 真实 API 调用/token（按新题 id 过滤） |

Git 工作区新增/修改（未 commit）：
- 修改：`backend/xueya/data/redesign/courses/operating-system.json`
- 新增 tracked 脚本：`scripts/r4/__init__.py`、`os_content_ch01_05.py`、`os_content_ch07_10.py`、`os_questions_ch01_03.py`、`os_questions_ch04_06.py`、`os_questions_ch07_08.py`、`os_questions_ch09_10.py`、`os_build_course.py`、`os_outline_migration.py`、`os_merge_audit_reports.py`、`os_token_report.py`
- 新增审核报告：`backend/xueya/data/redesign/audit/audit-v2-os-r4-c01.json` … `-c10.json`、`-rerun-01.json` … `-rerun-04.json`、`-final.json`
- 新增：本记录与 `R4_证据/os/*`

临时文件（不入库）：`.tmp/r4-os/`（DB 副本、candidates、backup、工作脚本）。

## 8. 与任务卡验收对照

| 验收项 | 结果 | 证据 |
|---|---|---|
| 课程 JSON 与 outline 章节/节点对齐（10 章 55 节点） | 达成（graph 65 节点 = 10 章 + 55 叶） | `os_course_stats.json`、`os_verify_only.json` |
| 新增/深化节点 L1/L2 非空且有实质内容 | 55/55；L1 均 119 字、L2 均 286 字；goals/example/misconceptions 全覆盖 | `os_node_coverage_and_types.json` |
| 本次新增题目全部有 v2 approved 审核记录 | 113/113 approved（14 批报告 + final 汇总） | `audit-v2-os-r4-final.json`、`os_audit_token_usage.json` |
| 已完成章的每个叶节点 ≥3 道已发布题且题型混合 | 55/55 叶节点 ≥3（3–7 道）、55/55 有 ≥2 种题型 | `os_verify_only.json`、`os_import_verify_only.json`、`os_node_coverage_and_types.json` |
| 不出现假来源、假进度、假题量 | 来源仅 outline 登记（reference_only/cc/index_only）；题量/通过数/token 均来自真实报告与 DB 查询 | 本记录第 3/4 节 |
| 不 commit / 不切分支 / 不 push / 不动交付库 | 达成；仅修改写作用域文件 | `git status` |

## 9. 续作建议

1. Lead 按第 6 节在交付库完成集成并回归（10 章 55 叶、published 211、gaps 空）。
2. 若后续调整任意题面，必须对该题定向重审（`audit_questions_v2 --ids`），通过后重新 apply；不要复用旧 approved。
3. 408 专用 OS 题库（单选/综合）与课程题分开建设、分开审核，勿把课程题计入 408 标准卷。

