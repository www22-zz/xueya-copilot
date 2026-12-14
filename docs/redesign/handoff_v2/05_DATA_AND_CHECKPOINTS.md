# 05_DATA_AND_CHECKPOINTS —— 数据库、题库、五套卷、检查点与防重复计费

## 1. 交付数据库快照（唯一权威数据）

- 快照方式：SQLite Backup API（源库运行中也可用），不含未提交 WAL。
- 源路径：项目根 .tmp/delivery/db/workspace.sqlite
- 交接包路径：xueya_handoff_20261213_v2.zip → delivery-db/workspace.sqlite
- SHA256：`d0117e9a41c3983da96356094e3389284ce7aa42d5202272b545c08cf6430fe3`
- bytes：15,794,176；capturedAt：2026-12-13 18:51 左右；源 mtime 18:47:58。
- 计数：questions 1931；active 1809；published 1809；quarantined 122；question_versions 4146；knowledge_nodes 489（chapters 76 + leaves 413）；course_catalog 8；papers 21；attempts 331；invocations 19（本库快照内的旧账本）。
- 注意：该快照**尚未包含** R1 第二批 15 道已 approved 修复（未集成），也**不包含** paper-01/03 预生成卷（它们在 pregen 隔离库，见第 5 节）。

## 2. 八门课程真实进度（交付库）

| 课程 | id | 章节 | 叶节点 | 已发布题 |
|---|---|---:|---:|---:|
| 数据结构 | course-data-structures | 10 | 64 | 251 |
| 计算机组成原理 | course-computer-organization | 7 | 46 | 169 |
| 操作系统 | course-operating-system | 10 | 55 | 211 |
| 计算机网络 | course-computer-network | 10 | 52 | 205 |
| 数据库 | course-database | 10 | 50 | 150 |
| 机器学习 | course-machine-learning | 10 | 49 | 155 |
| 深度学习 | course-deep-learning | 10 | 49 | 147 |
| AI Agent | course-ai-agent | 9 | 48 | 146 |
| **合计** | | **76** | **413** | **1434** |

- 课程题全部 scene=course，不进 408 标准卷；每叶 ≥3 道已发布题、题型混合、verify-only gaps={}。
- 内容为原创转述/撰写，参考来源与许可记录在各 R4_*_课程建设记录.md 与课程 JSON sources；禁止把参考教材原文/真题抄入库。

## 3. 408 题库真实数量

- 题库文件：backend/xueya/data/redesign/exam408-generated.json（440 题）。
- 交付库 exam408 published：**375** 道 = single 351 + comprehensive 24。
- 综合题池（按分值）：13 分 6 道、10 分 9 道、8 分 3 道、7 分 3 道、9 分 3 道；不同 seed 可组不同 41–47 组合（3 seed 已验证）。
- 408 隔离题：65 道（quarantined）。
- 距整改包建议 1020 道仍有差距；后续扩容必须走 qa-v2.0，不得把隔离/候选/课程题计入。

## 4. R1 第二批 leftover（已生成、部分审核、未集成）

- 候选文件：backend/xueya/data/redesign/r1-leftover-repairs.json（36 道：408 16 + 课程 20；CO 16/DS 20；version=2；含 nodeIds）。
- 审核报告：
  - audit-v2-leftover-pilot.json（2 approved）
  - audit-v2-leftover-408.json（14：13 approved/1 rejected）
  - audit-v2-leftover-merged.json（合计 15 approved / 1 rejected，注明课程 20 未审）
- 结果：**15 approved（408 CO 8 + 408 DS 7）**；**1 rejected**（ai408b-ds-s0098，答案口径不唯一，保持隔离）；**20 课程候选未审**（严禁集成）。
- 15 approved 未集成到 exam408-generated.json / 交付库；集成步骤见 02 P0-2。
- 未修复隔离题逐题分类：R4_证据/r1-leftover/unfixed_list.json（122 道：approved 15、rejected 1、课程待审 20、旧 10 分综合 4、近重复 12、同模板组 27、OS/CN 不在 JSON 25、其他 18）。
- 近期审核用量：15 calls / prompt 12,046 / completion 3,853 / list_cost 0.0041187 / allowance 0.00148275 / cost=0；无挂起 requestId。
- 防重复计费：审核器按内容哈希缓存；同内容续跑不会重复调用；付费批量审核需显式授权。

## 5. 五套预生成 AI 原创卷（当前 2/5 成功）

> 运行脚本：scripts/r5/pregenerate_papers.py；隔离库：.tmp/r5-pregenerated/db/workspace.sqlite（不是交付库）；manifest：.tmp/r5-pregenerated/manifest.json；证据：docs/redesign/第二轮整改/R4_证据/r5/pregenerated/；后台进程已在交接时停止。

| 套 | 状态 | paperId / requestId | 说明 |
|---|---|---|---|
| 1 | **succeeded** | paper-ai-realtime-596acba697c93a213a43352351126b314931 / ai-exam-request-15b4d47c70130109d3102ae7859b2f39af8d7685（op p01-a2） | 47/150/47 approved/owner 私有；148 calls/176,493 token/list_cost 0.0490357；首试失败 request a765232…（槽位38，38/47） |
| 2 | failed（两次） | a1 ai-exam-request-a77799553880da716e1e8a1555444dff983ffd9a（AI_TIMEOUT，42/47）；a2 ai-exam-request-52e63b10f71f71430a1815e32d7d41d521214ae6（retry exhausted 槽位44，43/47） | 未出卷；恢复需 --papers 2 --retry-failed（新付费尝试） |
| 3 | **succeeded** | paper-ai-realtime-28d4e071cfcf1f8a8d2f01d4ebb5223c9e67 / ai-exam-request-61046f25d93f64f91ac960678e80ce68c918327b（op p03-a1） | 47/150/47 approved；167 calls/211,775 token/list_cost 0.05975965 |
| 4 | interrupted | operationId r5-pre-20261213-p04-a1；requestId ai-exam-request-056636ac40786d8b18efdf877fe3dee20904c88a | DB status=running、approved 草稿 0、job 2c811809-51ec-43c2-a340-d933b2d0f311 中止；无部分卷；恢复：--papers 4（复用该 request，不新建付费请求；应用启动会回收 job） |
| 5 | 未开始 | — | 恢复：--papers 5 |

- 预生成总用量（6 次真实请求/5 次有调用）：825 calls；prompt 640,329/completion 326,361/total 966,690；list_cost 合计 0.27235356；billed cost 0；allowance 末次观测 0.00017721。
- 防重复计费规则：已 success 的 paper-01/03 不得重建；paper-02 只有显式 --retry-failed 才新建付费请求；paper-04 不得用新 operationId 另建；先 --status。
- 真实考试复核：scripts/r5/real_exam_verify.py；paper-01 真实 HTTP 考试全链路 96/96、131/150（客观 76+主观 55）；paper-03 只读复核通过；证据 R4_证据/r5/real-exam/。

## 6. 实时 AI 命题（用户触发路径）

- 真实成功：request ai-exam-request-9aa90647d3da0ff4f0880e8ab7fba53a8d256222 → paper-ai-realtime-9c6c3562c1f78fbe4efa2096464f9818f33f；47/47 approved，761.7s；真实开考→47 作答→交卷 98/150。
- 用量：164 calls；prompt 141,278/completion 62,944/total 204,222；list_cost 0.05453639；allowance 0.00018306；billed cost 0；amountStatus=reported。
- 证据：R4_证据/r5/real-path.json、real-path-poll.jsonl、real-path-checkpoint.json，历史失败 attempt2/3/4 保留。

## 7. R5 编程实战

- 后端 backend/xueya/code_practice.py：15 题（10 judgeReady、5 仅样例）；56 条隐藏用例由参考实现真跑生成并复核；attempt/operationId 幂等；本机可信执行（非公开沙箱）。
- 前端 practice-view.js 编程实战入口：列表/编辑器/样例/提交/参考实现/课程回跳；74/74 浏览器检查、16 截图、77 前端测试。

## 8. 检查点与恢复命令

- 交付库备份目录（本机 .tmp/delivery/backup-*）：p0、r1-repairs、r4c2、r4s、os-migration、cn-migration、ml-course、r4-dl、r4-cods、r4-agent、r4-db-course、r1-courses 等（按集成顺序，均可回溯）。
- R5 pregen：.tmp/r5-pregenerated/{manifest.json, checkpoints/, db/workspace.sqlite, run-all.log, handoff-checkpoint.json}。
- R5 实时：.tmp/r5/{progress.json, db/, 证据}。
- R1 leftover：.tmp/r1-leftover/{quarantine_inventory.json, candidates.json, approved-report.json, checkpoint.json}。
- R6：.tmp/r6-gap/CHECKPOINT.md + 证据脚本。
- 媒体：.tmp/media-verify/（WAV/结果；原始音频不入库）。
- 账本：.tmp/ai-content/calls.jsonl（所有 AI 调用 usage/cost，不含密钥；**不要提交到 Git**，随数据包私人转移）。
- 无挂起但未落盘的任务：交接时所有子 Agent 已停止；paper-04 的 running request 已记录（见上）；没有需要 kill 的其他后台进程/服务。

## 9. 交接数据包内容（xueya_handoff_20261213_v2.zip）

必须包含：
1. delivery-db/workspace.sqlite + SHA256；
2. ai-content/calls.jsonl（用量/成本台账，无密钥）；
3. r5-pregenerated/（manifest、checkpoints、run-all.log、handoff-checkpoint；不含重复 db）；
4. r5/（progress.json、必要证据；不含重复 db）；
5. r1-leftover/（inventory、candidates、approved-report、checkpoint）；
6. r6-gap/CHECKPOINT.md；
7. media-verify/ 的 JSON 结果（WAV 可选）；
8. 本 handoff_v2 文档（也已在 git 中）；
9. SHA256SUMS.txt。

**不要包含**：.env、任何 API Key/令牌、生产 .xueya-data、账号密码、浏览器配置、无关用户资料。GitHub 公开仓库也不包含数据库/证据原图之外的必要文件之外的敏感数据。
