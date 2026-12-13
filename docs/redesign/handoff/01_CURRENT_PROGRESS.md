# 01 · R1–R6 真实进度与验收状态

> 结论：**未完成第二轮整改，不能签署验收**。以下只记录实际文件/测试/数据，不使用百分比替代功能。

## R1 题库质量返工与发布门禁 —— 功能完成，内容仍需补修

### 已完成
- 新审核服务 `backend/xueya/question_audit.py`：
  - 结构检查（题干/选项/答案/解析、内嵌选项、未落实修题提示、重复选项、评分点/分值）；
  - 参数化确定性验证（顺序表插入移动、行优先数组地址、明确取整的折半查找）；
  - 独立求解（不提供答案/解析，要求推导+逐选项分析+唯一性/歧义）与独立语义/教学复核；
  - 审核证据字段、content hash、规则版本 `qa-v2.0`。
- schema v4：`backend/xueya/sql/007_question_audit.sql`，新增 `question_audits`、`question_publications`、`question_audit_events`；catalog gate `qa:gate-version=qa-v2.0` 已激活。
- 门禁已接入：课程题列表/节点题/题目详情/作答、标准卷池、AI 模板列表与克隆；未发布/隔离/内容哈希不符不可见。
- 已知错误修复：`ai408-ds-s001`、`s018`、`s027`；原错误版本保存于 `backend/xueya/data/redesign/audit/legacy-v1/original-exam408-generated.json`，修订版保留 `previousVersions`。
- 全量审核（真实 API，mimo-v2.6-pro，602 次，prompt 713,515 / completion 317,862 tokens，金额 unknown）：
  - 408 专用 329：通过 221 / 隔离 108；
  - 四科课程 522：通过 406 / 隔离 116；
  - 旧 AI 卷 47：通过 26 / 隔离 21（整卷不可用，模板已隔离）。
- 数据隔离：DB `question_publications` published 627 / quarantined 224；有效试题目录只返回已发布题。
- 回归测试 `tests/python/test_question_audit_v2.py`：4 passed（旧错误拒绝、修订通过、结构拒绝、gate/哈希/隔离、版本保留）。
- 报告/证据：`docs/redesign/第二轮整改/R1_题库质量返工报告.md`，`backend/xueya/data/redesign/audit/`（逐题报告、R1_质量统计、R1_分层抽检 40 单选+7 综合）。

### 未完成/遗留
- 108+116 道隔离题仍未修复，当前不发布；不得批量改回。
- v2 标准卷所需综合题严重不足：仅 3 道通过（DS2、CO1），且分值为旧 10 分，无法填 v2 槽位 13/10/10/13/8/7/9。
- R4 新生成 7 道综合题候选：3 通过、4 拒绝，**尚未合并进题库**（见 05）。
- 课程源文件缺少 subject/topic/courseId；apply 脚本/DB 曾出现 subject 空导致 gate 池为空，已在交付 DB 手工修复，但**导入脚本仍需正式修复**。
- `ai_templates` 已过滤 status=ready，旧 AI 模板已 quarantine；旧的已提交 paper 快照仍可作为历史记录。

## R2 标准模拟考试 —— 代码/测试完成，整卷验收被 R4 阻塞

已完成：
- 蓝图 v2：`backend/xueya/data/redesign/exam408-blueprint-standard-v1.json`，47 题/150 分/180 分钟，题号/科目/分值固定（单选1-40×2；综合41-47 13,10,10,13,8,7,9；四科45/45/35/25）；旧蓝图拒绝。
- `catalog_exam.py`：槽位组卷、真实 points/版本快照、缺口明示/不重复抽题、服务器 deadline、save/submit 原子校验、截止后不可改答案但可幂等结算、答案隔离、自评/AI 参考评分守恒、并发提交一次性、AI 模板过滤。
- `catalog_api.py`：AI 评分路径事务/防泄漏；`catalog_exam` 池已接入 R1 publication gate。
- 测试：`tests/python/test_stage06_catalog_exam.py` 12 passed；与 R1/R6 聚焦联合 17 passed。
- 报告：`docs/redesign/第二轮整改/R2_考试正确性报告.md`。

未完成：
- 真实非空整卷无法生成：R1 gate 后综合题池缺口（gaps 41/44/45/46/47 等），必须 R4 补题后再做开考→非空作答→交卷→报告证据。
- 旧 standard 试卷快照（blueprintVersion=null、题序/分值旧）**不可当 v2 标准卷展示/验收**；只能作历史记录。

## R3 UI 视觉重构 —— 未实现，仅基线与调研

- 两个 UI Agent 均按交接指令停止，**未修改 `frontend/js/course-center.js`、`course-center.css`、`exam408-center.js`、`exam408-center.css`**，未创建星轨新文件；UI 仍是旧版。
- 已产出基线截图：`docs/redesign/第二轮整改/R3_证据/course/`（课程书架/主页/星轨/练习，1440×900，旧版对照）。
- 已确认的接口/技术发现：
  - `window.XueyaCourseCenter.mount(el,parts)`、`window.XueyaExam408.mount(el,parts)` 兼容接口；新增星轨文件需 course-center.js 动态注入（index.html 未加载）。
  - `/nodes/{id}` 的 questions 当前有 SQL 字段缺失问题（未 SELECT visibility），应使用 `/courses/{id}/questions` 按 nodeId 过滤；这是待修后端 bug。
  - catalog 节点无法走旧 `/favorites/toggle`；收藏需新 API 或本地/明确未接通。
  - `syllabus_mappings` 为空，408 考频/范围筛选没有真实数据；不得造假。
  - 标准卷池缺口会返回 409，前端需用 raw fetch 读取 gaps（spaceFetch 丢 body）。
  - 浏览器 Playwright 必须把 TEMP/TMP 指到仓库内，否则 EPERM。
- 参考稿：`docs/学涯_第二轮整改包/学涯_第二轮整改包/05_核心页面参考.html`；必须恢复纵向书封/书脊、逐层知识星轨、宽详情、三栏练习、沉浸考试与真实报告。

## R4 课程内容与题库建设 —— 目录完成，正文/题目大部分未完成

已完成：
- `docs/redesign/第二轮整改/课程大纲/`：8 门课程目录（79 章/415 叶节点，2026.12-r4.1），35 条来源/许可登记（cc 9、authorized 8、public_domain 1、reference_only 15、index_only 2、unknown 0），SUMMARY.md 指出现有四门课的缺口与补题优先级。
- 现有四门课程（上一轮遗留）已跑 R1 审核并 gate：
  - DS 180 题（122 通过/58 隔离），CO 126（93/33），OS 108（98/10），CN 108（93/15）；共 522。
- R4 综合题候选：`backend/xueya/data/redesign/r4-comprehensive-candidates.json` 7 题；审核报告 `audit-v2-r4-comprehensive.json`；3 通过（c41 DS13、c42 DS10、c45 OS8），4 拒绝（c43 CO10、c44 CO13、c46 OS7、c47 CN9）。**未合并题库/未导入 DB**。
- 额外综合题生成脚本 `scripts/generate_r4_extra.py`，但生成批次在交接时只产出前 3 个候选、未写文件（不完整，见 05）。

未完成：
- 四门基础课的完整章节/深化讲解：现有 DS 10、CO 7、OS 6、CN 6 章，按 R4 目录均有缺口（OS 缺虚拟内存/文件/I/O；CO 缺校验码/CPU 控制；CN 缺组帧/MAC/CSMA/CA/VLAN/STP 等；DS 缺并查集/KMP nextval 等）。
- 数据库、机器学习、深度学习、AI Agent 四门课程：只有目录，无正文/题目/导入。
- 408 题库目标（单科 250/250/200/180，综合 40/40/35/25，总计 1020 建议）远未达到；当前通过 627（含课程复用）且综合缺口大。
- 真题索引 846 条仅索引；137 条 verified_index 元数据，获授权题面/可作答真题=0（见 05）。

## R5 实时 AI 原创命题与编程实战 —— 未开始

- 无用户触发→任务→分批生成→新审核→整卷验证→个人试卷→开考的真实异步工作流；旧 `generate_ai_exam.py` 是离线脚本，20261213 旧模板已被 R1 隔离。
- 无实时进度/取消/恢复/预算账本 UI；无新审核通过的 AI 原创卷（目标五套）。
- 编程实战：上一轮只有 `reference_only_offline` 代码阅读；无编辑器/判题/隐藏测试接入。
- AI 伴学和 AI 评分端点有旧实现与证据，但 R5 仍需按新门禁重走。

## R6 学习闭环 —— 部分旧能力，未完成统一

- 已有 `CatalogRepository.review_questions`/`mastery`、`/catalog/review`、`/catalog/mastery`、课程页“学情与错题”标签（上一轮）；R1 gate 后只统计已发布题。
- 未完成：
  - 旧错题本与新 catalog 统一去重/场景维度；旧入口仍独立。
  - 知识掌握画像（真实证据/未练习不伪造）与复练闭环不完整。
  - 个人资料扩展层/关联/解除/A-B 隔离、跨课程学习闭环、完整 E2E/视觉回归。
  - R1 后部分历史作答对应题目已 quarantine，需要迁到“历史/纠错说明”而非直接丢失；尚未实现。

## 当前测试状态

- 已运行：R1 `test_question_audit_v2.py` 4 passed；R2 `test_stage06_catalog_exam.py` 12 passed；R1+R2+R6 聚焦联合 17 passed。
- 全量 `pytest` 最后一次在 R1/R2 改动前为 1191 passed / 6 skipped / 0 failed；**R1/R2 后尚未重跑全量**，新 Agent 应在稳定后重跑并记录。
- UI 无新版截图/浏览器验收；只有旧版基线。

## 验收状态

- R1：机制完成，但内容未全部通过，**不是已验收题库**。
- R2：代码/测试完成，整卷因题池不足未验收。
- R3：未实施。
- R4：目录完成，正文/题目/四门扩展课未完成。
- R5：未开始。
- R6：部分旧能力，未完成。
- 不得标记任何阶段已完成/已负责人验收。
