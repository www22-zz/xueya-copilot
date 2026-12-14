# task-24 R5 真实 AI 卷考试复核 — 交接检查点

- 生成时间：2026-12-13T21:36+0800
- 状态：核心考试全链路验证已完成并通过（96/96 检查，0 失败）；已生成 succeeded 卷 2 张均完成只读复核；Playwright 截图未执行（可选证据）；后台预生成已在交接时停止（paper-04 queued、paper-05 未开始，无卷可复核）。
- 分支：remediation/r1-r6-20261213（未 commit / 未切分支 / 未 push）
- 付费调用：0 次（provider=NoModel，考试链路不需要模型；未发起任何付费 API 调用）

## 结论

| 项目 | 结果 |
|---|---|
| 复核试卷 | paper-01：paper-ai-realtime-596acba697c93a213a43352351126b314931（AI 原创卷，requestId ai-exam-request-15b4d47c70130109d3102ae7859b2f39af8d7685） |
| 卷面契约 | 47 题 / 150 分 / 蓝图 v2 / mode=ai_original / owner=account-93b6bab55b44685d2f78d8258dc85c93ec32a8e8 / 47 题 personal 且 owner 匹配 / 47 approved 版本 / 47 approved 审核 / 0 question_publications / paper_answers=47 |
| 真实 HTTP 全链路 | GET 详情 → start（180 分钟服务端时钟）→ 局部保存 → 刷新续考（deadline 不重置）→ 全量非空作答（40 单选 + 41–47 小问文本）→ 交卷（自评分）→ report，全部 2xx |
| 交卷分数 | 131 / 150（客观 76 + 自评主观 55；pendingPoints=0；scoringMode=self-assessment；逐题上限与总分守恒成立） |
| 答案可见性 | 交卷前 answers={}、题面/小问无 answer/reference（DB 中 7 条小问含 reference，HTTP 全部隐藏）；交卷后 answers=47 且 rubric 可见 |
| 幂等 | 重复交卷（更换自评分）返回同一结果/同一 submittedAt；attempts 仍 47 行、总分为 131、revision 不变 |
| 跨账号 | r5-exam-other：detail/start/answers/submit/report 全 403 PAPER_FORBIDDEN，列表不含该卷；未登录 401 LOGIN_REQUIRED |
| 状态机 | 交卷后 start→400 EXAM_ALREADY_STARTED，answers→400 EXAM_NOT_STARTED；考试中 POST /catalog/attempts→403 EXAM_ANSWER_FORBIDDEN |
| pending 评分态 | 标准卷 paper-0fc79f67fc2351169c7059b96da5a42543ea832d：score 80/150、pendingPoints=70、scoringMode=pending、7 题 pending；重复交卷幂等 |
| DB 台账 | 47 attempts 唯一 idempotency key；grading_method = 40×deterministic-v1 + 7×self-assessment-v1；scoreSum=131、maxScoreSum=150 |
| 公共题池 | 考试前后 questionsTotal=1978、publicFixedQuestions=1931、questionPublications=1931 均不变（AI 题 0 发布） |
| 逐张只读复核 | succeeded 卷 2 张（paper-01、paper-03）静态 evidence 与独立 DB 重算均通过（47/150/ownerPrivate/47 approved/公共池未新增）；paper-02=failed（AI_EXAM_AUDIT_RETRY_EXHAUSTED）；paper-04=queued、paper-05 未开始（后台已停止） |

## 改动文件清单（全部在工作区，未提交）

新增：
- scripts/r5/real_exam_verify.py（--mode full / recheck，NoModel 防付费，pregen DB 只读复制）
- docs/redesign/第二轮整改/R4_证据/r5/real-exam/result.json（96/96 检查）
- docs/redesign/第二轮整改/R4_证据/r5/real-exam/exam-flow.json
- docs/redesign/第二轮整改/R4_证据/r5/real-exam/db-before-exam.json
- docs/redesign/第二轮整改/R4_证据/r5/real-exam/db-after-exam.json
- docs/redesign/第二轮整改/R4_证据/r5/real-exam/succeeded-papers-recheck.json
- docs/redesign/第二轮整改/R4_证据/r5/real-exam/paper-detail-before-start.json
- docs/redesign/第二轮整改/R4_证据/r5/real-exam/http-calls.json
- docs/redesign/第二轮整改/R4_证据/r5/real-exam/run-log.txt
- docs/redesign/第二轮整改/R4_证据/r5/real-exam/HANDOFF-task24.md（本文件）
- .tmp/r5-real-exam/**（隔离 DB 副本与调试/日志，未提交）

修改（追加段落）：
- docs/redesign/第二轮整改/R5_实时命题记录.md（新增“真实 AI 卷考试复核”段）

明确未改：backend/**、frontend/**、.env、.tmp/delivery/**、.tmp/r5-pregenerated/**（仅只读打开）；未 git commit/切分支/push。

## 恢复命令（可安全重复执行，0 付费调用）

    # 1) 完整考试全链路（重建隔离副本 → 起真实 uvicorn → 真实 HTTP 全流程；无需付费模型）
    .venv\Scripts\python.exe -X utf8 scripts/r5/real_exam_verify.py --mode full --no-browser

    # 2) 仅逐张只读复核当前所有 succeeded 预生成卷（可选等待后台生成新卷，最多 600 秒）
    .venv\Scripts\python.exe -X utf8 scripts/r5/real_exam_verify.py --mode recheck --wait-seconds 600

    # 3) 可选：加上 Playwright 截图（试卷/考试/报告页）
    .venv\Scripts\python.exe -X utf8 scripts/r5/real_exam_verify.py --mode full

说明：full 模式每次都会从 .tmp/r5-pregenerated/db/workspace.sqlite 重新做只读快照（sqlite backup），因此可反复执行，不污染 pregen 库；考试写操作只进入 .tmp/r5-real-exam/db/workspace.sqlite。NoModel 会在任何模型调用时抛错并计数，result.json 中 paidModelCalls 恒为 0。

## 未完成 / 需要 lead 注意

1. Playwright 截图未产出：本次以 --no-browser 运行；如需页面级证据，执行上面的 full（不加 --no-browser），会输出 browser-*.png 并把结果并入 result.json。
2. paper-03 已 succeeded 并复核通过（paper-ai-realtime-28d4e071cfcf1f8a8d2f01d4ebb5223c9e67，requestId ai-exam-request-61046f25d93f64f91ac960678e80ce68c918327b）；paper-02 failed（requestId ai-exam-request-52e63b10f71f71430a1815e32d7d41d521214ae6，审计重试耗尽）；paper-04 在 manifest 中为 queued（requestId ai-exam-request-056636ac40786d8b18efdf877fe3dee20904c88a），后台生成已被 lead 在交接时停止，未产生试卷；paper-05 未开始。后续如重新启动生成，成功一卷后执行 --mode recheck 即可补复核，无需重跑考试。
3. 防重复计费说明：本任务脚本无任何模型调用；若 lead 决定停止后台生成，请直接终止 pregenerate_papers.py 进程（它按 operationId/requestId 幂等续跑，已 approved 槽位不会重复付费；重新执行同一 --papers 参数是续跑而非重复计费）。不要用 --retry-failed 重新触发已 failed 请求，否则会产生新的付费尝试。
4. 交接时无任何进程/服务在跑：考试用 uvicorn 已在脚本结束时关闭；pregen 生成进程已被 lead 停止。task-24 核心交付已完成（考试链路 + 全部 succeeded 卷复核），因 Playwright 截图可选证据未产出，任务卡仍保持 in_progress 由 lead 决定是否标完成。