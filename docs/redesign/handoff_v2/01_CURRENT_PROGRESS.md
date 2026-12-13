# 01_CURRENT_PROGRESS —— R1–R6 真实完成情况（截至 2026-12-13 交接）

> 判定原则：只有“代码已实现 + 真实数据/真实业务路径验证 + 证据可复现”才算“完成且已验证”。
> “代码已实现但未经真实业务验收”“内容已生成但未审核”“部分完成”“未开始”“失败/阻塞”分别如实标注。
> 与上一轮交接（c839a62）相比，本轮把 R3 从零实现、R4 八门课程建成、R5 实时命题/编程实战跑通、R6 学习闭环补齐，并切换文本模型到 OpenCode Go deepseek-v4.1-flash。

## 总览（与 c839a62 比较）

| 阶段 | 上一轮交接时 | 当前状态 | 结论 |
|---|---|---|---|
| R1 题库质量/门禁 | 部分修复，408 有 quarantine | qa-v2.0 全库门禁；408 修复 43 道、课程修复 59 道已发布；剩余 quarantine 122（408 65+课程 57）；第二批 15 approved 未集成、20 课程候选未审 | **部分完成** |
| R2 标准模拟考试 | 蓝图/验收存在但未完全落地 | 47 题/150 分/180 分钟 v2 标准卷真实可用；HTTP 35/35、浏览器 17/17；综合题池 24 道 | **完成且已验证** |
| R3 UI 重构 | 尚未实现 | 课程域 + 408/考试域重写；最终视觉 158/158 检查、93 截图（8 课程数据） | **完成且已验证**（有已知非阻断缺口） |
| R4 课程与 408 内容 | 仅 OS/CN 部分内容 | **8 门课程全部建成并发布**（数据结构/计组/OS/CN/数据库/ML/DL/AI Agent），413 叶、1434 道课程题；408 库 440 题、published 375；距 1020 目标仍有差距 | **课程完成；408 专项扩容未达标** |
| R5 实时 AI 命题 | 只有模板/空壳 | 后端真实 47 题整卷成功、真实考试 131/150；UI fake-provider 61/61；五套预生成 2/5 成功（paper-01/03），paper-02 failed，paper-04 queued、paper-05 未开始；编程实战后端+UI 完成 | **主要能力完成；五套卷未完成** |
| R6 学习闭环 | 未实现 | 后端 summary/review/weak-points/mastery/retry/personal links；UI 统一错题本/复练/掌握画像；53/53；新修 408 复练提交缺口（7 测试+31/31），但**最新补丁后未跑全量 pytest** | **基本完成**（全量回归待补） |

## R1 题库质量与发布门禁

**完成且已验证：**
- 全库发布门禁 qa-v2.0：结构、确定性/程序验证、独立求解、语义/教学复核、publication gate；未发布/隔离/哈希不符不可见、不可组卷。
- 参数化程序求解器 backend/xueya/exam_verifiers.py（散列/FIFO/Cache/流水线/银行家/子网/RTT/慢启动等）接入审核；可计算综合题以程序结果作独立证据。
- fill 匹配器修复：接受独立求解答案数组任一命中、带边界标点的“答案（解释）”前缀；拒绝不同术语/更长单词前缀（11 单测）。
- 408 隔离题修复 43 道（同 id 新版本，旧版本与隔离记录保留，2 道仍拒绝）。
- 课程隔离题修复 59 道（CO 20/DS 39）重新审核全部 approved 并发布；课程 quarantine 116→57。
- 当前交付库：questions 1931、active 1809、published 1809、quarantined 122（exam408 65 + course 57）、versions 4146。
- 证据：R1_题库质量返工报告.md、R1_隔离题修复记录.md、audit-v2-*.json、R1_分层抽检.json。

**部分完成/未完成：**
- 第二批 leftover：36 道候选（408 16 + 课程 20）已生成并通过结构/确定性预检；真实审核结果 **15 approved（408 CO 8 + 408 DS 7）/1 rejected/20 课程未审**；15 道 approved **尚未集成到交付库**（见 02/05）。
- 剩余 122 道隔离题的逐题分类见 R4_证据/r1-leftover/unfixed_list.json（旧 10 分综合题 4、近重复 12、同模板组 27、OS/CN 不在当前 JSON 25、其他 18 等）；不得把隔离题计入有效题库。

## R2 标准模拟考试

**完成且已验证：**
- v2 蓝图：47 题/150 分/180 分钟；单选 1–40×2；综合 41–47：13/10/10/13/8/7/9；科目 45/45/35/25；旧蓝图拒绝。
- 标准卷池仅 scene=exam408（课程题不自动取得 408 资格）；综合题池 24 道（13 分 6、10 分 9、8 分 3、7 分 3、9 分 3），不同 seed 可组不同 41–47 组合（实测 3/3）。
- HTTP 验收 scripts/acceptance_r2_standard_exam.py：35/35；浏览器 scripts/acceptance_r2_exam_browser.py：17/17（建卷/开考/保存/刷新续考/交卷/报告守恒/幂等/权限）。
- 证据：R2_考试正确性报告.md、R2_证据/（含最新 acceptance JSON）。

## R3 UI 重构

**完成且已验证：**
- 课程域：course-center.js/css 重写 + course-star-map-v2.js/css；书架书封/线稿、课程主页、逐层星轨（缩放/拖动/搜索/掌握状态/考纲空态）、760–920px 详情弹窗、三栏章节练习、课程资料、空态/错误态。
- 408/考试域：exam408-center.js/css 重写；首页四入口、历年真题年份二级、考点专项四科树、模拟考试列表、沉浸整卷（服务器计时/答题卡 1–40/41–47/标记/自动保存/刷新续考/单题模式）、真实报告、学情分析。
- 最终视觉证据（冻结快照、8 课程/published 1809）：课程域 102/102、52 截图；408/考试域 56/56、41 截图；合计 158/158、93 截图，三视口、0 pageerror、0 非预期 console error、0 横向溢出；v2 标准卷真实生成/开考/交卷（paper-1f0629a4…）。
- 修复：408 首页考点专项卡片此前聚合全部 8 门课程，已改为只统计 4 门 408 课程（4 门课程 · 217 考点 · 836 课程题）。
- 证据：R3_证据/course-final（102 检查/52 图）、exam408-final（56/41）、R3_进展_course/exam.md（旧 course-v2/exam408-v2 保留作历史）。
- 已知非阻断：收藏/考频/大纲接口未接通；课程题 difficulty/topic 为空；知识图谱仅两层；真题仅 846 索引不可作答；AI 评分未触发。

## R4 课程与 408 内容

**完成且已验证：**
- 8 门课程已发布（交付库）：数据结构 10 章/64 叶/251 题、计组 7/46/169、OS 10/55/211、CN 10/52/205、数据库 10/50/150、机器学习 10/49/155、深度学习 10/49/147、AI Agent 9/48/146；共 76 章、413 叶、1434 道课程题。
- 每叶 ≥3 道已发布题、题型混合（single/multiple/fill/short），verify-only gaps 全空；课程题 scene=course、不进 408 标准卷。
- 408 专用：exam408-generated.json 440 题；published exam408 375（single 351 + comprehensive 24）。
- 页面与数据一致：书架 8 张卡片数字逐门与 API 对得上；3 个视口截图；标准卷验收不回归。
- 证据：各课程 R4_*_课程建设记录.md、R4_证据/{os,cn,ml,dl,db-course,co,ds,agent,r4c2,r4s,r1-repair}、R4_证据/final/final-db-and-api-stats.json。

**未达标/部分：**
- 408 专项题距离整改包建议 1020 道仍有差距（当前 375）；新增应以质量门禁为准，不凑数。
- 8 门课程达到最低内容/题量验收，但部分新课程 L3/实践深度可继续加强。

## R5 实时 AI 命题与编程实战

**完成且已验证：**
- 后端 backend/xueya/catalog_ai_exam.py：owner 幂等请求、5 API、47 槽位 v2 蓝图、分批生成、逐题四层审核、每槽重训练、失败原因/取消/jobs.retry、单事务生成 owner 私有 ai_original 卷与审核证据（不写 publication/不复用旧模板）。
- 真实用户路径成功：request ai-exam-request-9aa90647d3da0ff4f0880e8ab7fba53a8d256222 → 47/47 approved（0 失败槽位，761.7s）→ paper-ai-realtime-9c6c3562c1f78fbe4efa2096464f9818f33f（47 题/150 分/180 分钟/v2/realtime=true）；真实开考→保存 47 作答→交卷 98/150（客观 28+自评 70）。调用 164 次/204,222 tokens/list_cost 0.05453639/allowance 0.00018306，billed cost 0。
- 独立复核（另一 Agent，只读副本+真实 HTTP）：paper-01 考试全链路 96/96，131/150（客观 76+主观 55，pending 0），重复交卷幂等、跨账号 403、答案交卷后可见；paper-01/paper-03 两张成功卷只读复核通过（47/150/owner 私有/47 approved/公共池未改）。
- 前端 UI：实时 AI 原创卷区域（创建/轮询/取消/失败原因/进入考试/已交卷/404）fake-provider 61/61、19 截图、0 pageerror。
- 编程实战：backend/xueya/code_practice.py（本机可信 Python、隐藏测试、attempt+operationId 幂等）；15 题中 10 题 judgeReady、56 条隐藏用例由参考实现真跑；前端编辑器/样例/隐藏测试 UI 完成（74/74 浏览器检查、16 截图、77 前端测试、21 相关后端测试）。
- 五套预生成卷：**paper-01 成功**（paper-ai-realtime-596acba…）、**paper-03 成功**（paper-ai-realtime-28d4e0…）；paper-02 failed（43/47，AI_EXAM_AUDIT_RETRY_EXHAUSTED）；paper-04 仅 queued request、paper-05 未开始。详见 05。

## R6 学习闭环

**完成且已验证：**
- 后端 backend/xueya/learning_loop.py：summary/review（场景维度去重、隔离/考试中/历史题说明）/weak-points/mastery/retry（幂等、不泄漏答案、答题后刷新）/personal links（A/B 隔离）/evidence；tests/python/test_stage11_learning_loop.py 11 passed；24 项真实数据证据（真实 attempts 331）。
- 前端 practice-view.js #space/review 统一学习闭环：概览/薄弱点/掌握画像/场景页签/隔离与考试中提示/复练闭环/空态；53/53 浏览器检查、11 截图、77 前端测试。
- 最新缺口修复（catalog.py + practice-view.js）：允许 exam408 场景题真实 attempt 提交（不降答案/考试门禁）；新增 tests/python/test_r6_exam408_retry.py 7 passed；相关门禁 19 passed；Playwright 31/31（真实 HTTP 提交后 review 16→15、summary 333、wrongQuestions 16；运行中试卷仍 403、未发布/他人题仍 403）。
- 证据：R6_学习闭环记录.md、R4_证据/r6/、R4_证据/r6-ui/、R4_证据/r6-gap/。

**已知边界（未完成/需产品决策）：**
- 最新 R6 修复后**尚未跑全量 pytest**（只跑相关 19/45 测试与浏览器证据）。
- 未开始(ready)试卷是否也要答案隔离，既有 running-only 口径未改。
- 旧 #space/review 固定题库视图被统一视图替代（旧函数保留）；408 场景复练已修复，可实测。
- 课程页概览面板受 index.html/course-center.js 只读约束，改为 #space/review 顶部面板。
