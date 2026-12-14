# R4 数据结构课程建设记录

日期：2026-12-13（Asia/Shanghai）　分支：remediation/r1-r6-20261213　任务卡：task-12（R4 CO/DS 课程叶节点补题与内容深化）
状态：**内容建设与隔离 DB 副本发布验证已完成（全叶 ≥3、题型混合、gaps 为空）**；真实审核分两阶段：第一批 mimo-v2.6-pro（17:08），补审与类型混合批 deepseek-v4.1-flash（17:56 起，OpenCode Go）。未 commit / 未切分支 / 未 push；未改 exam408-generated.json、其他课程 JSON、backend/**、frontend/**、共享脚本、.env、.tmp/delivery。**最终数字见 §10。**

## 0. 结论摘要（真实数字）

| 指标 | 数值 |
|---|---:|
| 交付库副本基线（.tmp/delivery/db 15:41 快照 → .tmp/r4-ds/db） | 60 叶，21 叶达标，39 叶 <3 题，合计缺口 58 题 |
| 新增 outline 叶节点 | 4（KMP next/nextval、并查集、关键路径、外部排序） |
| 原有节点内容深化 | 2（B 树插入分裂/删除合并、外部排序衔接） |
| 课程叶节点（改后） | 64（60 + 4） |
| 新撰题目 | 70 道（single 13 / multiple 2 / fill 40 / short 15） |
| 本地结构+确定性预检 | 70/70 PASS（0 error） |
| 真实 v2 审核（mimo-v2.6-pro，batch 2 / workers 2） | 70 题：**approved 55 / rejected 15** |
| 已发布到隔离 DB 副本（.tmp/r4-ds/db） | 45 题（55 道 approved 中的非 short 题）；active 677→732、published 677→722 |
| 当前叶覆盖（verify-only） | **45 / 64 达标，19 个叶仍 <3**（见 §5 与证据 JSON） |
| 未发布/未审（pending） | 15 道改写后待重审（rejected）+ 10 道 approved short（补 answer 指针后待重审） |
| 真实 API 调用 / token | 70 次（solve 35 + review 35）/ 89,087 tokens（prompt 62,690 + completion 26,397）；金额 **unknown**（供应商未返回费用） |

**阻塞原因**：2026-12-13 17:19 起 MiMo API 对审核模型 mimo-v2.6-pro 返回 HTTP 402 Insufficient account balance；17:25 lead 用最小探针独立复核同样 402。按 lead 指示已停止全部真实 API 生成/审核/重试，本轮未再发起付费调用。

## 1. 基线与缺口（交付库副本实测）

- 副本：Copy-Item .tmp\delivery\db\workspace.sqlite .tmp\r4-ds\db\workspace.sqlite。
- 基线命令：python -m scripts.import_course_incremental --course-file backend/xueya/data/redesign/courses/data-structures.json --data-dir .tmp/r4-ds/db --verify-only
- 基线结果：gate qa-v2.0，leaves 60，covered 21，gaps 39 → 逐叶缺口合计 58 题（明细 .tmp/r4-ds/baseline.json、证据 R4_证据/ds/）。
- 缺口原因：课程 JSON 中 58 道旧题在 R1 v2 审核中为 rejected_v2（DB 中 quarantined、未发布），使对应叶 published 不足 3；本轮按「每题真实审核后发布」补齐，不复用被隔离旧题、不伪造来源。

## 2. 内容建设（按 outline 深化/补齐）

新增节点按 docs/redesign/第二轮整改/课程大纲/courses/01-data-structures.json 的真实考点组织，保留旧节点 ID（未做节点 ID 重构，因此**不需要迁移脚本**）：

| 新节点 | 标题 | 对应 outline 考点 | 内容要点 |
|---|---|---|---|
| ds-c04-n7 | KMP next 与 nextval 构造 | ds-c04-n04 next/nextval | 1 起始下标约定、next 递推、nextval 规则、abaabc 完整推导、匹配示例、误区 |
| ds-c05-n7 | 并查集：集合的树形表示 | ds-c05-n08 并查集（408 新增） | 双亲数组、Find/Union、路径压缩、按秩/按大小合并、O(α(n))、Kruskal 判环 |
| ds-c06-n7 | 关键路径完整流程（AOE 网） | ds-c07-n07 关键路径 | ve/vl 正逆拓扑递推、e/l 与余量、完整算例（工期 9）、非唯一与缩短限制 |
| ds-c08-n7 | 外部排序与多路归并 | ds-c09-n06 外部排序 | 两阶段、S=⌈log_k m⌉、I/O 估算 2n(1+S)、败者树、置换-选择排序、误区 |

原有节点内容深化（仅内容，题目不变、不触发重审）：

| 节点 | 深化内容 |
|---|---|
| ds-c07-n4 B 树与 B+ 树 | 补 m 阶 B 树插入分裂、删除借位/合并的完整步骤 |
| ds-c08-n6 排序算法比较与外部排序 | 补外部排序与 n7 的衔接、路数与趟数关系 |

来源与许可：沿用课程既有 src-408-syllabus-review（index_only，仅元数据/索引）与 src-ds-public-outline（reference_only，MIT OCW 6.006 目录级参考）；正文为原创转述，未复制任何教材/课件/真题原文。

## 3. 题目建设

- 需求来源：.tmp/r4-ds/baseline.json 的逐叶 need（3 − published），加 4 个新叶各 3 题，合计 70 道。
- 题型按节点混合：新叶与缺口≥2 的叶采用 single/fill/short 组合，缺口 1 的叶优先 fill；新增题题型为 single 13 / multiple 2 / fill 40 / short 15，避免「清一色单选」。
- 计算题在题面内给全参数，解析给出可复核推导；本轮不使用 code 题型。
- 本地预检：对 70 题跑 backend.xueya.question_audit 的 structural_check 与 deterministic_check，全部 PASS（0 structural error、0 deterministic fail，见 .tmp/r4-ds/questions.json 的 lint 字段与 R4_证据/ds/authored-questions.json）。
- 题目 id 规则：nodeId-r4q<n>；审核未通过的题一律不写入课程 JSON/DB。

## 4. v2 审核过程与结果（真实 API）

- 命令：python -m scripts.r4.co_ds_audit --course ds --mode full --tag full-01（内部调用 scripts.audit_questions_v2.run，模型 mimo-v2.6-pro，batch_size=2、workers=2，按内容哈希缓存于 .tmp/qa-audit/cache）。
- 报告：backend/xueya/data/redesign/audit/audit-v2-ds-r4-full-01.json（70 题）、合并报告 audit-v2-ds-r4-merged.json（approved 55 / rejected 15）。
- 审核链：结构检查 → 确定性检查（题模不适用时记 not_applicable）→ 独立求解（不展示答案，要求推导/逐项判断）→ 语义+教学复核（对照标准答案、解析与独立解）。全部为 **AI 独立求解 + AI 语义/教学复核 + 程序结构检查，不声称任何人工审核**。

### 4.1 15 道 rejected 及离线修订（修订后尚未重审 → pending，未发布）

| id | 原拒绝主因 | 离线修订要点 |
|---|---|---|
| ds-c01-n5-r4q1 | 独立求解对循环次数/边界有歧义 | 题干改为 n=1024 的具体计数，答案 10240，消除边界歧义 |
| ds-c01-n6-r4q1 | 尾递归优化导致 O(1) 歧义 | 题干明确「不进行尾递归优化，按常规递归分析」 |
| ds-c03-n3-r4q1 | 独立求解把后缀表达式算错（缺 d） | 题干补出等价括号形式 (a+(b*c))-d |
| ds-c04-n7-r4q2 | 独立求解 next 推导有误 | 题干直接给出 next=[0,1,1,2,2,3]，只考 nextval 递推 |
| ds-c04-n7-r4q3 | 独立求解用错 next 导致模拟不一致 | p2 题干给出 next 数组，明确失配位置与回退要求 |
| ds-c05-n6-r4q1 | 解析中深度加权表述引起复核误判 | 改为「WPL=合并结点权值之和 3+6+9+15=33」为主，深度式保留并核对 |
| ds-c05-n6-r4q2 | 哈夫曼左右顺序未约定 → 编码不唯一 | 题干约定「权值小者作左孩子、左 0 右 1」，编码唯一 |
| ds-c07-n2-r4q1 | 触发折半查找确定性题模却缺取整约定（needs_manual） | 题干补 mid=⌊(low+high)/2⌋ 向下取整 |
| ds-c07-n2-r4q2 | 同上 | 同上 |
| ds-c07-n2-r4q3 | 同上 + 不成功查找比较次数口径分歧 | 补取整约定；p2 只考成功查找最大比较次数（=树高 4） |
| ds-c07-n5-r4q2 | short 的 p2 未填导致独立校核不完整 | 改为 fill（成功 ASL=1.8，线性探测完整表已核对） |
| ds-c08-n6-r4q2 | 多选选项下标被独立求解错位 | 改为 fill（堆排序性质），避免下标口径 |
| ds-c08-n7-r4q3 | 读写次数/初始段长度口径未写明 | 题干写明按记录数计、初始段恰 1000、生成段与每趟读写各一次 |
| ds-c10-n1-r4q2 | p2 空间复杂度口径有歧义 | p2 只保留最坏比较次数 m+n-1 的证明 |
| ds-c10-n3-r4q1 | 触发折半查找题模缺取整约定 | 题干补向下取整 |

另有 **10 道 approved short** 按项目课程 short 题约定补充 answer="见各小问的参考答案与评分点。"（OS/CN 课程同约定，判分用 parts）。该字段使内容哈希变化，因此这 10 题同样列为 **pending，待重审后才发布**；本轮未把其最终版本写入课程 JSON。

## 5. 隔离 DB 副本发布验证（已完成部分）

发布链（脚本 scripts/r4/co_ds_publish.py，对隔离副本 .tmp/r4-ds/db，未触碰交付库）：

    1) apply_question_audit --report audit-v2-ds-r4-merged.json --source courses/data-structures.json --data-dir .tmp/r4-ds/db --apply --update-source
    2) import_course_incremental --course-file courses/data-structures.json --data-dir .tmp/r4-ds/db --apply
    3) 再次 apply_question_audit ... --apply --update-source（导入时附加 subject/topic/courseId 元数据使哈希变化，需追加版本并发布）
    4) import_course_incremental ... --verify-only

结果（.tmp/r4-ds/publish-evidence.json、R4_证据/ds/）：

| 指标 | before | after |
|---|---:|---:|
| questions active / quarantined | 677 / 181 | 732 / 181 |
| question_versions | 1941 | 2041 |
| publications published / quarantined | 677 / 181 | 722 / 181 |
| question_audits approved / rejected | 677 / 226 | 732 / 226 |
| 叶覆盖 | 21 / 60 | 45 / 64 |

- 逐题校验 45 题：active + review_status=approved + current_version 与 publication 版本/哈希一致 + audit verdict=approved 且 publication.audit_id 链接到该 audit 行 + knowledge 节点匹配 → **0 failures**（R4_证据/ds/db-question-checks.json）。
- 说明：10 道 approved short 已作为 v1 导入 DB（active、尚无 publication），不计入覆盖；待重审通过后由 apply 追加版本并发布。
- verify-only 最终 JSON（当前真实状态，gaps 非空）：见 R4_证据/ds/verify-only-final.json，leaves 64、covered 45、gaps 19（ds-c07-n2=0；ds-c03-n3、ds-c05-n6、ds-c01-n6、ds-c04-n7 =1；其余 13 个叶=2）。
- 备份：每次 apply 前自动复制 .tmp/r4-ds/db/workspace.before-r4-*.sqlite（最早已含交付库原始快照 workspace.before-r4-172542.sqlite）。
- 交付库 .tmp/delivery/db 全程只读未改；lead 集成时按 §8 重跑即可。

## 6. 证据清单（docs/redesign/第二轮整改/R4_证据/ds/）

| 文件 | 内容 |
|---|---|
| audit-summary.json | 审核汇总（70/55/15、按题型/按节点、逐题 verdict 与失败原因） |
| authored-questions.json | 70 道自撰题全文（含 lint 结果） |
| coverage-before-after.json | 逐叶 published 前后对比 |
| db-question-checks.json | 45 道已发布题的 DB 逐题校验（0 失败） |
| verify-only-final.json | verify-only 真实输出（gaps 非空） |
| token-usage.json | 真实 API 调用与 token（金额 unknown） |
| r4-summary.json | 汇总快照 |

脚本（均在 scripts/r4/，本任务新增）：co_ds_common.py、ds_content.py、ds_questions_01..04.py、ds_questions_all.py、co_ds_audit.py、co_ds_build.py、co_ds_publish.py、co_ds_evidence.py。

## 7. 中间状态：未完成 / 阻塞（17:31 快照，已被 §10 解除）

1. **API 余额阻断**：审核模型 mimo-v2.6-pro 返回 HTTP 402；25 题（15 道改写 + 10 道补 answer 指针的 short）尚未重审，因此未达「所有叶 ≥3 已发布题」。
2. 待重审后：重新 merge → build → publish → verify。
3. 剩余 19 个叶的缺口全部来自上述未发布题；ds-c07-n2 仍为 0（3 题全部 rejected 待重审）。
4. 未做：交卷/UI/学习闭环（属其他任务卡）；未改交付库、未合入任何未审核题。
5. 真实 API 金额 unknown（供应商未返回价格）；70 次调用/89,087 tokens 为 .tmp/ai-content/calls.jsonl 精确统计。

## 8. 续跑 / Lead 集成步骤

额度恢复后（仅审核通过的题才允许导入发布）：

    # 1) 只重审 pending 的 25 题（真实 API，batch 2 / workers 2，有限重试；完整 id 列表见 .tmp/r4-ds/progress.json）
    .venv\Scripts\python.exe -m scripts.r4.co_ds_audit --course ds --mode retryloop --attempts 4 --ids "<pending ids>" --tag retry-03
    # 2) 合并报告
    .venv\Scripts\python.exe -m scripts.r4.co_ds_audit --course ds --mode merge
    # 3) 重建课程 JSON（只纳入 approved 且哈希匹配的题）
    .venv\Scripts\python.exe -m scripts.r4.co_ds_build --course ds --write
    # 4) 发布到交付库副本（lead 恢复/备份交付库后执行；交付库路径按 lead 约定）
    .venv\Scripts\python.exe -m scripts.r4.co_ds_publish --course ds --apply
    # 5) 证据
    .venv\Scripts\python.exe -m scripts.r4.co_ds_evidence --course ds

集成前需要 lead 确认：交付库当前状态与 .tmp/delivery/db 快照一致；发布前先备份交付库；audit-v2-ds-r4-merged.json 的 approved 才是合入白名单。

## 9. 声明

- 本批审核全部为 AI 独立求解 + AI 语义/教学复核 + 结构检查，**不声称人工审核**；未通过 v2 的题未发布、未在课程 JSON 标记 approved。
- 未虚构来源、进度或 token；金额 unknown 如实记录。
- 未改 exam408-generated.json、其他课程 JSON、backend/**、frontend/**、共享脚本、.env、.tmp/delivery；未 commit / 切分支 / push。
## 10. 续跑与最终状态（2026-12-13 17:55–18:10，deepseek-v4.1-flash）

> §0–§8 是 17:31 余额阻断（HTTP 402）时的中间快照，仅保留过程记录；**最终数字、发布结果与费用以本节及 R4_证据/ds/ 下的文件为准**。

**模型切换**：API 恢复后按 lead 要求，文本模型统一切换为 OpenCode Go 的 **deepseek-v4.1-flash**（生成与审核同模型），不再使用 mimo-v2.6-pro。先以 2–4 题小批验证：4 题全部通过、失败原因均为题目个别问题而非系统性问题；随后扩大，质量门禁未降级（未把任何 rejected 标 approved）。

**最终审核（真实 API，全部题均通过 v2）**

| 批次 | 模型 | 题数 | approved | rejected |
|---|---|---:|---:|---:|
| 第一批（17:08–17:14） | mimo-v2.6-pro | 70 | 55 | 15 |
| 补审（17:56–18:04） | deepseek-v4.1-flash | 25 | 25 | 0 |
| 类型混合批（18:00–18:05） | deepseek-v4.1-flash | 20 | 20 | 0 |
| **合计（合并报告）** | — | **90** | **90** | **0** |

- 15 道 rejected 的修订见 §4.1；其中 CRC 取余题在新模型下仍被算出错误余数（模型侧算术错误，题目本身 001 经两套独立方法核对），已改为海明码构造题（数据 1101 → 1010101）后通过。
- 合并报告：backend/xueya/data/redesign/audit/audit-v2-ds-r4-merged.json（approved 90 / rejected 0）。

**最终发布（隔离 DB 副本 .tmp/r4-ds/db；交付库未动）**

| 指标 | before（交付库 15:41 快照） | after |
|---|---:|---:|
| questions active / quarantined | 677 / 181 | **767 / 181** |
| question_versions | 1941 | 2121 |
| publications published | 677 | **767** |
| 叶覆盖（verify-only） | 21 / 60 | **64 / 64，gaps = {}** |

- 逐题校验 90 题全部 active + approved + publication 版本/哈希一致 + audit 链接一致 + knowledge 匹配：**0 失败**。
- verify-only 最终输出：leaves 64、covered 64、gaps {}（R4_证据/ds/verify-only-final.json）。
- **题型混合补齐**：原 20 个"3 道全单选"叶节点各补 1 道非单选择题（fill 11 / multiple 8 / short 1），补后 mono-type 叶 **20 → 0**；全课程新增题 90 道，题型 single 13 / multiple 10 / fill 51 / short 16。

**token 与费用（真实用量，.tmp/ai-content/calls.jsonl 精确统计）**

| 模型 | 调用 | prompt | completion | total tokens | 费用 |
|---|---:|---:|---:|---:|---|
| mimo-v2.6-pro（第一批） | 70 | 62,690 | 26,397 | 89,087 | unknown（MiMo 未返回价格） |
| deepseek-v4.1-flash（Go） | 52 | 48,200 | 23,209 | 71,409 | cost=0（Go 订阅额度覆盖）；list_cost 0.02108014 / allowance 0.01264808 |
| **合计** | **122** | 110,890 | 49,606 | **160,496** | — |

**余下工作（不属于 task-12 写作用域）**：approved 内容由 lead 集成到交付库（§8 的命令已在隔离副本完整跑通，可直接复用）；UI/交卷/学习闭环属其他任务卡。2 次 402 失败请求不计费、未产生 token。
**lead 集成命令**（先备份交付库，再把 --data-dir 指向交付库目录；该命令已在隔离副本验证 gaps={}）：

    .venv\\Scripts\\python.exe -m scripts.r4.co_ds_publish --course ds --apply --data-dir <交付库目录>

集成后复核：

    .venv\\Scripts\\python.exe -m scripts.import_course_incremental --course-file backend/xueya/data/redesign/courses/data-structures.json --data-dir <交付库目录> --verify-only
