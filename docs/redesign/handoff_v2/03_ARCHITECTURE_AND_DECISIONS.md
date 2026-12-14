# 03_ARCHITECTURE_AND_DECISIONS —— 本轮架构变化、接口、审核机制与技术约束

## 1. 仓库与运行边界（保留）

- 仓库：C:/Users/24210/Desktop/web；后端 Python/FastAPI；前端原生 HTML/CSS/JS；所有 AI 只调用外部 API，**无本地模型/GPU/CUDA**。
- 主服务：backend/xueya/server.py；create_app(Config) 工厂；catalog 功能由 Config.catalog_enabled 控制。
- 生产数据 .xueya-data、正式端口 4173 未被本轮整改触碰；所有整改数据写入隔离交付库 .tmp/delivery/db/workspace.sqlite。
- 本轮未合并 main、未 force push、未改 remote/仓库可见性；新增交接分支 handoff/xueya-r1-r6-20261213-v2。

## 2. 模型配置（本轮最重要的架构决策）

用户明确要求：
1. **全部文本模型只用 OpenCode Go 订阅的 deepseek-v4.1-flash**；
2. MiMo 只用于 TTS/ASR/图像理解。

实现：
- Config（backend/xueya/config.py）：
  - 文本：base_url=https://opencode.ai/inference/go/openai/v1（可由 MIMO_BASE_URL 覆盖）；model=deepseek-v4.1-flash（MIMO_MODEL）；session_id（MIMO_SESSION_ID）。
  - 音频：audio_base_url/audio_api_key/audio_model=mimo-v2.5-tts/asr_model=mimo-v2.5-asr（MIMO_AUDIO_*）。
  - 图像：image_base_url/image_api_key/image_model=mimo-v2.6-flash（MIMO_IMAGE_*）；未配置时回退音频/主配置。
- backend/xueya/provider.py：OpenAI-compatible 流式/非流式；在 host 含 opencode.ai 时自动附加 x-opencode-session（Go 计划必需，否则 400 MissingSessionID）；usage 记录 opencode.list_cost/allowance/cost/billing_source。
- scripts/ai_content_client.py：生成/审核客户端，DEFAULT_MODEL=STRONG_MODEL=deepseek-v4.1-flash；同样带 x-opencode-session；账本 .tmp/ai-content/calls.jsonl（jsonl，含 usage/cost/billing，不含密钥）。
- learning_ui_api.py：TTS/ASR/图像走独立 MiMo NativeProvider；文本/聊天/审核走主 provider。
- 关键约束：**不要把任何文本任务切回 MiMo**；不要再使用 mimo-v2.6-pro 等文本模型；MiMo 充值仅恢复音频/图像。

## 3. 题库质量与发布门禁 qa-v2.0

- 审核四层：结构检查 → 确定性/程序验证 → 独立求解（不含答案）→ 语义/教学复核；发布门禁 publication gate。
- AUDIT_VERSION='qa-v2.0'，RULES_VERSION='rules-2026-12-13'；只有 approved + publication 才可见/可组卷；隔离题不可见、不进标准卷。
- backend/xueya/exam_verifiers.py：参数化程序求解器（散列/页面置换/流水线/银行家/子网/RTT/慢启动等）；可计算题以程序结果作为独立证据。
- fill 匹配（question_audit.py）：接受独立求解返回数组任一命中、带边界标点的“答案（解释）”前缀；拒绝不同术语/更长单词前缀。
- 发布流程（不要绕过）：
  - 课程题库：scripts/import_course_incremental --apply → scripts/apply_question_audit --report … --apply --update-source → scripts/import_course_incremental --verify-only。
  - 408：apply_question_audit 到 exam408-generated.json 对应数据源。
- 禁止手写 approved、禁止把 quarantine 计入有效题、禁止用未审核内容发布。

## 4. 数据库（SQLite）核心表

- questions / question_versions / question_audits / question_publications / question_knowledge / knowledge_nodes / courses / course_catalog。
- attempts（作答与复练，owner、question_id、scene、paper_id、idempotency）；papers/paper_questions（考试/AI 原卷）；invocations（模型账本）；jobs（JobQueue）。
- 本轮迁移：课程增量导入 scripts/import_course_incremental.py（保留历史版本/发布）、AI 原卷由 catalog_ai_exam.py 单事务写入 personal 题与审核行，不写 publication；R6 作答支持 scene=exam408（catalog.py ATTEMPT_SCENES）。
- 备份：所有写库前后用 SQLite Backup API（不要直接拷主文件忽略 WAL）；本轮交接包 DB 快照即 backup API 生成。

## 5. R5 实时 AI 命题架构

- backend/xueya/catalog_ai_exam.py（install_ai_exam）：
  - 5 个 API：创建/列表/详情/取消/事件；owner + operationId 幂等。
  - 47 槽位 v2 蓝图（40 单选×2 + 综合 13/10/10/13/8/7/9），分批生成（BATCH_SIZE=2）、每槽候选、逐题四层审核、每槽重试（当前 RETRY_LIMIT=4）、失败原因/取消、jobs.retry 续跑。
  - 分段 JobQueue（每段一个审核批），单事务组装 owner 私有 ai_original 卷 + personal 题 + question_audits；不写 publication、不复用旧模板、公共池不新增。
  - 超时：MAX_CALL_TIMEOUT=150（生成优先）、审核 60；JobQueue handler timeout=590；生成/审核分级。
  - 真实成功：paper-ai-realtime-9c6c3562…（47/47，98/150 交卷）；另有预生成 paper-01/03 成功。
- scripts/r5/run_realtime_ai_exam.py：真实用户路径证据；scripts/r5/pregenerate_papers.py：五套预生成卷脚本（隔离 DB 副本、真实账号、逐套 checkpoint、--status/--report-only/--retry-failed）。
- scripts/r5/real_exam_verify.py：对已生成 AI 卷做真实 HTTP 考试全链路复核（无模型调用）。

## 6. R6 学习闭环架构

- backend/xueya/learning_loop.py（install_learning_loop）：summary/review（场景维度去重）/weak-points/mastery/retry（幂等、不泄漏答案）/personal links/evidence。
- 前端 practice-view.js：#space/review 统一视图（概览/薄弱点/掌握画像/场景页签/隔离提示/复练/空态）；复练提交走 catalog/attempts。
- 最新修复：catalog.py 允许 scene=exam408 attempt；practice-view.js 按题目真实 scene 提交；保留 running-only 答案门禁、visibility/publication/owner 隔离。
- 已知产品决策未做：未开始(ready)试卷答案隔离口径需另行确定。

## 7. R3 UI 架构与只读约束

- course-center.js/css + course-star-map-v2.js/css（星轨动态注入，未改 index.html/app.js）；exam408-center.js/css 重写；practice-view.js 承载练习/学习闭环/编程实战入口。
- 408 首页卡片：只统计 SUBJECTS 四门课程（课程 id course-data-structures/computer-organization/operating-system/computer-network），不要聚合全部 8 门课程。
- 视觉证据：R3_证据/course-final、exam408-final（158/158 检查、93 截图、三视口、0 pageerror/溢出）。
- 已知 UI 限制：收藏/考频/大纲未接通；课程题难度/topic 为空；知识图谱仅两层；真题仅索引；AI 评分未触发（预算 0）。

## 8. 其他关键决策

- 真实 API 调用必须记录 usage/cost/allowance；OpenCode Go billed cost=0（订阅），list_cost 仅参考；MiMo 音频金额 unknown。
- 不做“半成品发布”：AI 整卷任何槽位审核失败则整卷不发布；预生成失败不产出部分卷。
- 不做假数据、不伪造审核、不把候选/隔离题计入有效题库。
- 密钥只在 .env（gitignored）；公开 GitHub 仓库不含数据库、.env、账号/令牌、生产数据；数据包单独私人转移。
- 不重写历史、不 force push、不随意合并 main；本轮成果在 handoff 分支。
