# R4 计算机组成原理课程建设记录

日期：2026-12-13（Asia/Shanghai）　分支：remediation/r1-r6-20261213　任务卡：task-12（R4 CO/DS 课程叶节点补题与内容深化）
状态：**内容建设与隔离 DB 副本发布验证已完成（全叶 ≥3、题型混合、gaps 为空）**；真实审核分两阶段：第一批 mimo-v2.6-pro（17:09），补审与类型混合批 deepseek-v4.1-flash（17:56 起，OpenCode Go）。未 commit / 未切分支 / 未 push；未改 exam408-generated.json、其他课程 JSON、backend/**、frontend/**、共享脚本、.env、.tmp/delivery。**最终数字见 §10。**

## 0. 结论摘要（真实数字）

| 指标 | 数值 |
|---|---:|
| 交付库副本基线（.tmp/delivery/db 15:41 快照 → .tmp/r4-co/db） | 42 叶，14 叶达标，28 叶 <3 题，合计缺口 33 题 |
| 新增 outline 叶节点 | 4（校验码、加法器与乘除法、机器级表示、硬布线与微程序控制器） |
| 原有节点内容深化 | 4（IEEE 754 特殊值、虚拟存储段式/段页式、汇编→机器码、流水线冒险） |
| 课程叶节点（改后） | 46（42 + 4） |
| 新撰题目 | 45 道（single 8 / multiple 2 / fill 26 / short 9） |
| 本地结构+确定性预检 | 45/45 PASS（0 error） |
| 真实 v2 审核（mimo-v2.6-pro，batch 2 / workers 2） | 45 题：**approved 34 / rejected 11** |
| 已发布到隔离 DB 副本（.tmp/r4-co/db） | 28 题（34 道 approved 中的非 short 题）；active 677→705、published 677→705 |
| 当前叶覆盖（verify-only） | **32 / 46 达标，14 个叶仍 <3**（见 §5 与证据 JSON） |
| 未发布/未审（pending） | 11 道改写后待重审 + 6 道 approved short（补 answer 指针后待重审） |
| 真实 API 调用 / token | 45 次（solve 22 + review 23）/ 53,308 tokens（prompt 37,965 + completion 15,343）；金额 **unknown**（供应商未返回费用） |

**阻塞原因**：2026-12-13 17:19 起 MiMo API 对审核模型 mimo-v2.6-pro 返回 HTTP 402 Insufficient account balance；17:25 lead 用最小探针独立复核同样 402。按 lead 指示已停止全部真实 API 生成/审核/重试。

## 1. 基线与缺口（交付库副本实测）

- 副本：Copy-Item .tmp\delivery\db\workspace.sqlite .tmp\r4-co\db\workspace.sqlite。
- 基线命令：python -m scripts.import_course_incremental --course-file backend/xueya/data/redesign/courses/computer-organization.json --data-dir .tmp/r4-co/db --verify-only
- 基线结果：gate qa-v2.0，leaves 42，covered 14，gaps 28 → 逐叶缺口合计 33 题（明细 .tmp/r4-co/baseline.json、R4_证据/co/）。
- 缺口原因：课程 JSON 中 33 道旧题在 R1 v2 审核中为 rejected_v2（DB 中 quarantined），使叶 published 不足 3；本轮按「每题真实审核后发布」补齐。

## 2. 内容建设（按 outline 深化/补齐）

新增节点按 docs/redesign/第二轮整改/课程大纲/courses/02-computer-organization.json 的考点组织，保留旧节点 ID（未做节点 ID 重构，因此**不需要迁移脚本**）：

| 新节点 | 标题 | 对应 outline 考点 | 内容要点 |
|---|---|---|---|
| co-c02-n7 | 校验码：奇偶校验、CRC 与海明码 | co-c02-n05/n06 校验码 | 码距与检错/纠错能力、CRC 模 2 除法完整算例（101001/1101→001）、海明码 1011→0110011 与校验子定位、误区 |
| co-c02-n8 | 加法器与乘除法运算 | co-c03-n01~n04 运算方法与电路 | 半加/全加器、Gi/Pi 与先行进位、32 位串行/CLA 延迟、原码一位乘与 Booth、恢复余数/加减交替除法 |
| co-c04-n7 | 机器级表示：选择、循环与过程调用 | co-c08-n05/n06 机器级表示 | 条件码 ZF/SF/OF、cmp+条件跳转、switch 跳转表、循环结构、call/ret、栈帧布局、寄存器约定、递归 |
| co-c05-n7 | 控制器：硬布线与微程序 | co-c09-n03/n04 控制器 | 硬布线设计四步骤与速度/灵活性、控存与微指令格式、三种编码方式、下地址形成、控存容量计算 |

原有节点内容深化（仅内容，题目不变、不触发重审）：

| 节点 | 深化内容 |
|---|---|
| co-c02-n3 IEEE 754 浮点数 | 补 ±0/非规格化/±∞/NaN、阶码偏移、隐藏位与有效精度 |
| co-c03-n6 虚拟存储器与 TLB | 补页表项字段、段式/段页式、两级查表、TLB 命中/缺失与缺页处理 |
| co-c04-n5 汇编与机器级程序 | 补预处理/编译/汇编/链接、可重定位目标文件与重定位概念 |
| co-c05-n5 流水线冒险 | 补结构/数据/控制冒险、转发与 load-use 停顿、分支预测 |

来源与许可：沿用课程既有 src-408-syllabus-review（index_only）与 src-co-public-outline（reference_only，MIT OCW 6.004 目录级参考）；正文为原创转述，未复制教材/课件/真题原文。

## 3. 题目建设

- 需求来源：.tmp/r4-co/baseline.json 的逐叶 need，加 4 个新叶各 3 题，合计 45 道。
- 题型按节点混合：single 8 / multiple 2 / fill 26 / short 9；fill 主要承载地址位段、CPI/AMAT、总线带宽、控存容量等计算点，short 承载流程化分析与推导。
- 4 道计算题带参数化 verification 块（backend/xueya/exam_verifiers.py 的 pipeline_cycles、amat_ns、direct_cache、performance），审核时由可信求解器提供独立数值基准：co-c05-n4（流水线周期 104）、co-c07-n2（AMAT=6ns）、co-c07-n5（直接映射 tag=16 位）、co-c07-n6（加速比 1.33）。
- 本地预检：45 题 structural_check + deterministic_check 全部 PASS（见 .tmp/r4-co/questions.json 与 R4_证据/co/authored-questions.json）。

## 4. v2 审核过程与结果（真实 API）

- 命令：python -m scripts.r4.co_ds_audit --course co --mode full --tag full-01（模型 mimo-v2.6-pro，batch_size=2、workers=2，按内容哈希缓存）。
- 报告：backend/xueya/data/redesign/audit/audit-v2-co-r4-full-01.json（45 题）、合并报告 audit-v2-co-r4-merged.json（approved 34 / rejected 11）。
- 全部为 **AI 独立求解 + AI 语义/教学复核 + 程序结构/参数化检查，不声称任何人工审核**。

### 4.1 11 道 rejected 及离线修订（修订后尚未重审 → pending，未发布）

| id | 原拒绝主因 | 离线修订要点 |
|---|---|---|
| co-c01-n1-r4q1 | 填空答案「编译器/编译程序」同义表述被判不一致 | 改为单选（编译程序 vs 汇编/解释/链接程序），答案唯一 |
| co-c01-n2-r4q1 | 填空「存储程序」表述变体被判不一致 | 改为单选（精确区分冯·诺依曼与哈佛结构） |
| co-c02-n7-r4q2 | 解析 CRC 余数错写 011（应为 001） | 修正余数为 001、发送码字 101001001，并补完整模 2 除法步骤 |
| co-c02-n8-r4q2 | CLA 延迟 O(log n)/O(1) 口径分歧 | 改为可判定的串行进位延迟问题（32 位约 32 倍） |
| co-c02-n8-r4q3 | 独立求解在乘法加/移过程算错 | p2 改为概念对比（原码一位乘 vs Booth 的步骤与符号处理） |
| co-c03-n1-r4q1 | 填空答案表述（64KB 写法）不一致 | 改为单选（32KB/64KB/128KB/512KB） |
| co-c04-n7-r4q3 | 汇编方言/栈帧细节未限定 → 判歧义 | 重写为条件码语义、cmp+条件跳转、call/ret 栈语义与栈帧内容（概念级、不依赖具体编译器） |
| co-c06-n2-r4q1 | MB 按 10^6 还是 2^20 有歧义 | 题干明确「按 1MB = 10^6 字节计算」 |
| co-c06-n4-r4q1 | 同上 | 题干明确十进制 MB 约定 |
| co-c07-n3-r4q1 | L2 全局缺失率/局部缺失率口径未写明 | 题干写明「全局缺失率=所有访问中需访问主存的比例」 |
| co-c07-n5-r4q2 | p2 地址位段切分被独立求解算错（行号） | p2 改为「主存块号 0x2468 mod 2048 求行号、div 求 tag」的可复核计算 |

另有 **6 道 approved short** 按项目课程 short 题约定补充 answer="见各小问的参考答案与评分点。"（OS/CN 同约定，判分用 parts），内容哈希变化，列为 **pending 待重审**，本轮未写入课程 JSON 最终版本。

## 5. 隔离 DB 副本发布验证（已完成部分）

发布链（脚本 scripts/r4/co_ds_publish.py，对隔离副本 .tmp/r4-co/db，未触碰交付库）：

    1) apply_question_audit --report audit-v2-co-r4-merged.json --source courses/computer-organization.json --data-dir .tmp/r4-co/db --apply --update-source
    2) import_course_incremental --course-file courses/computer-organization.json --data-dir .tmp/r4-co/db --apply
    3) 再次 apply_question_audit ... --apply --update-source（元数据使哈希变化，追加版本并发布）
    4) import_course_incremental ... --verify-only

结果（.tmp/r4-co/publish-evidence.json、R4_证据/co/）：

| 指标 | before | after |
|---|---:|---:|
| questions active / quarantined | 677 / 181 | 705 / 181 |
| question_versions | 1941 | 1997 |
| publications published / quarantined | 677 / 181 | 705 / 181 |
| question_audits approved / rejected | 677 / 226 | 705 / 226 |
| 叶覆盖 | 14 / 42 | 32 / 46 |

- 逐题校验 28 题：active + review_status=approved + current_version 与 publication 版本/哈希一致 + audit verdict=approved 且 publication.audit_id 链接到该 audit 行 + knowledge 节点匹配 → **0 failures**（R4_证据/co/db-question-checks.json）。
- 说明：6 道 approved short 已作为 v1 导入 DB（active、尚无 publication），不计入覆盖；待重审通过后由 apply 追加版本并发布。
- verify-only 最终 JSON（当前真实状态，gaps 非空）：见 R4_证据/co/verify-only-final.json，leaves 46、covered 32、gaps 14（co-c02-n7/co-c02-n8/co-c01-n2 =1，其余 11 个叶=2）。
- 备份：每次 apply 前自动复制 .tmp/r4-co/db/workspace.before-r4-*.sqlite。
- 交付库 .tmp/delivery/db 全程只读未改。

## 6. 证据清单（docs/redesign/第二轮整改/R4_证据/co/）

| 文件 | 内容 |
|---|---|
| audit-summary.json | 审核汇总（45/34/11、按题型/按节点、逐题 verdict 与失败原因） |
| authored-questions.json | 45 道自撰题全文（含 lint 结果与 verification 块） |
| coverage-before-after.json | 逐叶 published 前后对比 |
| db-question-checks.json | 28 道已发布题的 DB 逐题校验（0 失败） |
| verify-only-final.json | verify-only 真实输出（gaps 非空） |
| token-usage.json | 真实 API 调用与 token（金额 unknown） |
| r4-summary.json | 汇总快照 |

脚本（均在 scripts/r4/，本任务新增）：co_ds_common.py、co_content.py、co_questions_01..03.py、co_questions_all.py、co_ds_audit.py、co_ds_build.py、co_ds_publish.py、co_ds_evidence.py。

## 7. 中间状态：未完成 / 阻塞（17:31 快照，已被 §10 解除）

1. **API 余额阻断**：mimo-v2.6-pro 返回 HTTP 402；17 题（11 道改写 + 6 道补 answer 指针 short）尚未重审，因此未达「所有叶 ≥3 已发布题」。
2. 待重审后：merge → build → publish → verify。
3. 剩余 14 个叶缺口全部来自上述未发布题。
4. 真实金额 unknown；45 次调用/53,308 tokens 为 .tmp/ai-content/calls.jsonl 精确统计。

## 8. 续跑 / Lead 集成步骤

额度恢复后（仅审核通过的题才允许导入发布）：

    # 1) 只重审 pending 的 17 题（真实 API，batch 2 / workers 2，有限重试；完整 id 列表见 .tmp/r4-co/progress.json）
    .venv\Scripts\python.exe -m scripts.r4.co_ds_audit --course co --mode retryloop --attempts 4 --ids "<pending ids>" --tag retry-03
    # 2) 合并报告
    .venv\Scripts\python.exe -m scripts.r4.co_ds_audit --course co --mode merge
    # 3) 重建课程 JSON（只纳入 approved 且哈希匹配的题）
    .venv\Scripts\python.exe -m scripts.r4.co_ds_build --course co --write
    # 4) 发布到交付库副本（lead 恢复/备份交付库后执行）
    .venv\Scripts\python.exe -m scripts.r4.co_ds_publish --course co --apply
    # 5) 证据
    .venv\Scripts\python.exe -m scripts.r4.co_ds_evidence --course co

集成前需要 lead 确认：交付库当前状态与 .tmp/delivery/db 快照一致；发布前先备份交付库；audit-v2-co-r4-merged.json 的 approved 才是合入白名单。

## 9. 声明

- 本批审核全部为 AI 独立求解 + AI 语义/教学复核 + 结构/参数化检查，**不声称人工审核**；未通过 v2 的题未发布、未在课程 JSON 标记 approved。
- 未虚构来源、进度或 token；金额 unknown 如实记录。
- 未改 exam408-generated.json、其他课程 JSON、backend/**、frontend/**、共享脚本、.env、.tmp/delivery；未 commit / 切分支 / push。
## 10. 续跑与最终状态（2026-12-13 17:55–18:10，deepseek-v4.1-flash）

> §0–§8 是 17:31 余额阻断（HTTP 402）时的中间快照，仅保留过程记录；**最终数字、发布结果与费用以本节及 R4_证据/co/ 下的文件为准**。

**模型切换**：API 恢复后按 lead 要求，文本模型统一切换为 OpenCode Go 的 **deepseek-v4.1-flash**，不再使用 mimo-v2.6-pro。先小批验证（4 题：2 通过 / 2 因个别问题被拒），修正解析与题型后复测通过，确认无系统性问题再扩大；质量门禁未降级。

**最终审核（真实 API，全部题均通过 v2）**

| 批次 | 模型 | 题数 | approved | rejected |
|---|---|---:|---:|---:|
| 第一批（17:09–17:13） | mimo-v2.6-pro | 45 | 34 | 11 |
| 补审（17:56–18:04） | deepseek-v4.1-flash | 17 | 17 | 0 |
| 类型混合批（18:00–18:05） | deepseek-v4.1-flash | 11 | 11 | 0 |
| **合计（合并报告）** | — | **56** | **56** | **0** |

- 11 道 rejected 的修订见 §4.1；小批发现 2 处需修内容：①CRC 取余题解析误写（改为海明码题，数据 1101 → 1010101）；②直接映射 short 的解析残留旧参数（改为主存块号 0x2468 取模计算，行号 1128、tag 4）。修正后均通过。
- 合并报告：backend/xueya/data/redesign/audit/audit-v2-co-r4-merged.json（approved 56 / rejected 0）。

**最终发布（隔离 DB 副本 .tmp/r4-co/db；交付库未动）**

| 指标 | before（交付库 15:41 快照） | after |
|---|---:|---:|
| questions active / quarantined | 677 / 181 | **733 / 181** |
| question_versions | 1941 | 2053 |
| publications published | 677 | **733** |
| 叶覆盖（verify-only） | 14 / 42 | **46 / 46，gaps = {}** |

- 逐题校验 56 题全部 active + approved + publication 版本/哈希一致 + audit 链接一致 + knowledge 匹配：**0 失败**。
- verify-only 最终输出：leaves 46、covered 46、gaps {}（R4_证据/co/verify-only-final.json）。
- **题型混合补齐**：原 11 个"3 道全单选"叶节点各补 1 道非单选择题（fill 4 / multiple 7），补后 mono-type 叶 **11 → 0**；全课程新增题 56 道，题型 single 8 / multiple 8 / fill 31 / short 9。

**token 与费用（真实用量，.tmp/ai-content/calls.jsonl 精确统计）**

| 模型 | 调用 | prompt | completion | total tokens | 费用 |
|---|---:|---:|---:|---:|---|
| mimo-v2.6-pro（第一批） | 45 | 37,965 | 15,343 | 53,308 | unknown（MiMo 未返回价格） |
| deepseek-v4.1-flash（Go） | 36 | 32,516 | 15,392 | 47,908 | cost=0（Go 订阅额度覆盖）；list_cost 0.01390562 / allowance 0.00834337 |
| **合计** | **81** | 70,481 | 30,735 | **101,216** | — |

**余下工作（不属于 task-12 写作用域）**：approved 内容由 lead 集成到交付库（§8 命令已在隔离副本跑通）；UI/交卷/学习闭环属其他任务卡。
**lead 集成命令**（先备份交付库，再把 --data-dir 指向交付库目录；该命令已在隔离副本验证 gaps={}）：

    .venv\\Scripts\\python.exe -m scripts.r4.co_ds_publish --course co --apply --data-dir <交付库目录>

集成后复核：

    .venv\\Scripts\\python.exe -m scripts.import_course_incremental --course-file backend/xueya/data/redesign/courses/computer-organization.json --data-dir <交付库目录> --verify-only
