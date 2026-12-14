# 03 · 架构、接口与关键决策

## 1. 技术栈与结构

- 前端：原生 HTML/CSS/JS，哈希路由 `#space/...`；设计 tokens 在 `frontend/css/stitch-theme.css`；现有壳 `frontend/index.html` + `frontend/js/app.js`。
- 后端：Python 3.13.9 / FastAPI / SQLite；主入口 `backend/xueya/server.py`。
- 数据：学习空间 SQLite；catalog 表 opt-in（`XUEYA_CATALOG_ENABLED=1`）；生产默认关闭且未迁移。
- 真实 AI：外部 MiMo API（OpenAI 兼容），无本地模型；真实调用由 `scripts/ai_content_client.py`（生成/审核）或 `backend/xueya/provider.py`（产品运行时）负责。

## 2. 权威数据与目录

- catalog schema v4（`backend/xueya/sql/004~007`）：
  - v1 基础 catalog；v2 `knowledge_nodes.owner_id`；v3 exam 字段 `papers.started_at/deadline/submitted_at/result_json`、`paper_responses`；v4 `question_audits`、`question_publications`、`question_audit_events`。
- 课程内容权威源文件：`backend/xueya/data/redesign/courses/*.json`（Git 跟踪）。
- 408 题库权威源文件：`backend/xueya/data/redesign/exam408-generated.json`（Git 跟踪）。
- 索引：`exam408-index.json`（846 条，index_only；无题面/答案）。
- AI 预生成卷：`backend/xueya/data/redesign/ai-exams/*.json`（旧卷已 rejected_v2/quarantine；不可作为 R5 证据）。
- 课程大纲/来源：`docs/redesign/第二轮整改/课程大纲/`（Git，八门目录，未生成正文/题目）。
- 审核报告：`backend/xueya/data/redesign/audit/*.json`（Git）；分层抽检 `R1_分层抽检.json`。

## 3. R1 审核与发布门禁（最重要）

流程：
```
候选题
→ structural_check (question_audit.py)
→ deterministic_check（可识别题模：插入移动/数组地址/明确取整二分）
→ 独立求解（不提供答案；推导+逐选项+唯一性/歧义）
→ 独立语义/教学复核（标准答案/解析/独立结果对照）
→ audit_payload verdict
→ question_audits 记录 + question_publications published/quarantined
→ catalog 查询/组卷/作答按 publication_ok(qid, version, content_hash) 过滤
```

- gate 开关：`meta['qa:gate-version'] = {version:'qa-v2.0',...}`；未设置时为 legacy 兼容（仅测试/旧库），当前 delivery DB 已设置。
- `CatalogRepository.publication_ok` / `set_audit_gate` / `publish_question` / `quarantine_question`；catalog 查询使用 `_question_allowed`。
- 审核脚本：`scripts/audit_questions_v2.py`（batch/workers/cache；真实 API）；修复：`repair_question_data.py`；应用：`apply_question_audit.py`；AI 模板：`apply_ai_paper_audit.py`。
- 旧题入口兼容：旧 practice bank 不迁移、不删除；新 catalog 对未通过 gate 的题不展示、不组卷、不标 approved。旧 750 题仅迁移记录，未审核不得进入新池。

**已知实现瑕疵**：
- `apply_question_audit.py` 目前用 source question 的 subject（课程源文件可能缺失），已手工修复 delivery DB；应修脚本从 DB 当前版本继承 subject/topic/courseId，并在发布前校验 subject 非空。
- `content_hash` 目前包含 subject 等元数据；源文件/DB 元数据差异会造成 hash 不一致。后续应统一 canonical content hash（type/prompt/options/parts/answer/explanation/difficulty）或强制导入前 metadata 对齐。
- `_question_allowed` 对 `review_status` 仍要求 `approved`（PUBLIC_REVIEW_STATUSES），R1 source status 用 `approved_v2`，DB 版本写 approved；不要混淆源状态与 DB 状态。
- AI 模板的旧的 paper body_snapshot 可能含 parts reference，读取用 `public_body` 过滤；新模板导入须确保 body 不含答案。

## 4. R2 考试

- 蓝图 v2：`backend/xueya/data/redesign/exam408-blueprint-standard-v1.json`，`BLUEPRINT_VERSION=2`；47 题/150 分/180 分钟；槽位 1-40 单选，41-47 综合 13,10,10,13,8,7,9；科目 DS45/CO45/OS35/CN25。
- `CatalogExamService`：`_pool` 必须经过 publication gate；组卷固化 slot/points/body snapshot/answer snapshot；`server_now` 可测试替换；save/submit 原子校验 owner/status/deadline；超时结算只结算截止前草稿；报告 `result.questions` 与 subjectStats 一致；AI 参考评分 endpoint 原子更新。
- 当前标准卷因综合槽位题池不足返回 `EXAM_POOL_INSUFFICIENT`，这是正确门禁；不要绕过。

## 5. R3 UI 复用

- `window.XueyaCourseCenter.mount(el, parts)` / `window.XueyaExam408.mount(el, parts)` 为 app.js 挂载接口；路由 `#space/learn/...`、`#space/exam408/...`。
- 现有 `frontend/js/app.js` 在 render 中调用这两个 mount，并先 unmount；新增星轨文件未在 index.html 加载，须由 course-center.js 动态注入。
- 旧课程图谱 `frontend/js/course-graph.js` 与 `course-star-map.css` 是用户的未提交修改；**只读参考，不能覆盖**。
- 旧 catalog 接口：`/api/learning/space/catalog/courses`、`/courses/{id}/graph`、`/nodes/{id}`、`/courses/{id}/questions`、`/progress`、`/review`、`/mastery`、`/exams`、`/exam-index`、`/exam/questions`。
- 已知 bug：`/nodes/{id}` 的 questions SQL 未 SELECT visibility（导致空）；可使用 `/courses/{id}/questions` + nodeId 过滤。收藏 API 只支持资料概念，catalog 节点无法收藏；`syllabus_mappings` 空，考频/考纲筛选无真实数据。

## 6. 关键决策

- D-R1-01：用 v2 门禁而不是批量重标；所有现有题重审，未通过隔离而非删除；旧版本/历史空卷保留。
- D-R1-02：结构+参数化确定性+独立求解+语义审校四层；可计算题优先确定性；不强迫全题人工（禁止声称人工审核）。
- D-R1-03：标准卷 v2 蓝图按整改包固定槽位/分值；不沿用旧 13/12/9/6；不将 10 分旧题缩放。
- D-R2-01：服务器时间/原子事务/截止后不改答案但可幂等结算；AI 评分与自评分开标记。
- D-R3-01：UI 仅改新页面文件，不动用户旧图谱文件；参考 HTML 只作设计参考，不复制演示数据。
- D-R4-01：课程目录来源/许可先登记，正文和题目必须过门禁才发布；课程题不自动获得 408 资格。
- D-R5-01：预生成/离线脚本不能冒充实时用户路径；实时任务必须 owner 幂等、进度、取消/恢复、真实 API 证据。
- D-R6-01：掌握度只用真实作答；旧错题与新 catalog 以权威数据源统一、场景分开，未练习不伪造。

## 7. 重要风险

- R4 内容量大且质量审核成本高；不能用生成量替代通过数。
- 真实 API 供应商错误/延迟；已有审核缓存可复用，但缓存需绑定内容/规则/model；不要无界重试。
- 生产默认 catalog 关闭、schema 未迁移；任何生产启用需负责人批准 + 备份 + 维护窗口。
- DB snapshot 含隔离测试账号/attempts（非生产），Git 不存 DB；不要公开上传。
