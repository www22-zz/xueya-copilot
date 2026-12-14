# 证据 04 · catalog API、答案边界与权限矩阵

## 1. Catalog API（新增，additive）

仅在 XUEYA_CATALOG_ENABLED=1 且 schema 已显式应用时挂载；前缀 /api/learning/space/catalog，沿用回环 Host/Origin/X-Xueya-Token/登录会话校验。

| 方法/路由 | 输入 | 输出/权限 |
|---|---|---|
| GET /status | — | schemaVersion、各表计数（不含敏感内容） |
| GET /courses | — | 当前 owner 可见课程：public 全部 + 本人 personal；不返回 candidate/legacy_unclaimed；video_catalog 标记 catalogOnly=true、published=false |
| GET /courses/{id} | — | 课程元数据；非 public 且非本人 → 403 COURSE_FORBIDDEN |
| GET /courses/{id}/graph | — | 节点/关系；只返回 public/personal 节点，个人课程仅 owner |
| GET /nodes/{id} | — | 节点、关系、可见题目摘要（无答案）、本人/公开资源 |
| GET /questions/{id} | — | 题面/选项/小问（无 answer/explanation/rubric）；candidate → 403 QUESTION_FORBIDDEN；个人题仅 owner |
| POST /attempts | questionId, scene, answer, operationId（scene 仅 course/algorithm） | 确定性客观题评分；非客观题 pending；exam408 严格考试 → STRICT_EXAM_NOT_ENABLED；相同 operationId 幂等 |
| GET /attempts/{id} | — | 仅本人；否则 403 ATTEMPT_FORBIDDEN |
| GET /papers/{id} | — | 仅 owner；running 时 answers={}；submitted 后才返回 paper_answers |
| GET /sources/{id} | — | 公开索引元数据或本人资料元数据；否则 403 SOURCE_FORBIDDEN |

所有错误沿用 {ok:false,error:CODE}；FORBIDDEN 统一 HTTP 403，NOT_FOUND 404，CONFLICT 409。

## 2. 权限矩阵（阶段 01 实现）

| 资源/场景 | public | personal owner | 其他登录用户 | 匿名 | 校验位置 |
|---|---|---|---|---|---|
| 课程元数据/图谱 | 读 | 读写（阶段 01 只读导入） | 仅 public | 401（账号已配置） | catalog.course/graph |
| 知识节点 | 读 | 仅本人 | 仅 public 节点 | 401 | catalog.node |
| 题目题面 | 读 | 仅本人 | 仅 public_fixed | 401 | catalog.visible_question |
| 候选题 | 不可见 | 不可见（无 reviewer 角色） | 不可见 | 401 | 无公开 API；不进入列表/检索/导出 |
| 作答 | 本人可写/读 | 本人 | 403 | 401 | catalog.submit_attempt/get_attempt |
| 试卷/答案 | public 试卷阶段 01 无创建能力 | owner 且交卷后才见答案 | 403 | 401 | catalog.paper |
| 资料元数据 | 索引元数据只读 | 本人 | 仅 public 元数据 | 401 | catalog.source |
| 旧接口（practice/space/platform） | 保持原有契约 | 原隔离逻辑 | 原隔离逻辑 | 原登录门禁 | 未改动 |

## 3. 考试答案边界（阶段 01 兼容修复，不等于完整考试系统）

1. 新 catalog 的 paper_answers 与 paper body_snapshot 分离；GET /papers/{id} 在 status=running 时 answers={}，提交后才返回答案；阶段 01 不提供创建/交卷严格考试的新 API（POST 交卷未实现）。
2. 现有 /api/practice/bank?source=workspace：若服务端检测到该账号存在 status=running 且 deadline 未过的 exam-session，则把该试卷题目 ID 的 answer/explanation/parts.reference 从返回中移除并标记 examAnswerRedacted=true；试卷到期后自动恢复，避免旧 running 记录永久锁定。
3. 现有 /api/ai|agent|topics|questions|suggestions：同一账号存在未过期 running exam 时服务端返回 409 EXAM_AI_FORBIDDEN；deadline 过期/缺失时不阻断。
4. 明确未解决：公共固定练习题（含 408 练习）本身是公开可练习内容，缓存过的答案、截图或同一题在练习入口的历史记录无法通过服务端保证保密；阶段 01 不宣称"本地自助练习可防作弊"。完整考试 UI、交卷、评分、AI 禁令全链路属阶段 06。
5. 旧试卷 artifact 仍保存 answer/explanation（历史数据需要），但旧 DTO 已在 submitted 前剥离；新 API 不读取旧 artifact，避免把旧数据直接暴露。

## 4. 自动化测试

| 测试 | 覆盖 | 结果 |
|---|---|---|
| tests/python/test_stage01_catalog_api.py | 双账号 HTTP：课程/节点/题目/作答/试卷跨账号 403；匿名 401；候选不可读；attempt 幂等与隔离；running 试卷无答案、submitted 后有答案；bank 答案脱敏；AI 409 与过期恢复 | 通过 |
| tests/python/test_stage01_catalog_schema.py | 候选/public/personal 查询隔离 | 通过 |
| tests/python/test_stage01_local_access.py | 非回环 Host、跨站 Origin、缺失/错误 token、默认兼容、登录门禁 | 通过 |
