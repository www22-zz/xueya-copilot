# 06 · 测试、证据与已知问题

## 1. 已实际执行

| 命令 | 结果 | 日志/证据 |
|---|---|---|
| `pytest -q tests/python/test_question_audit_v2.py` | **4 passed** | 本次交接前运行 |
| `pytest -q tests/python/test_stage06_catalog_exam.py` | **12 passed** | R2 报告 |
| 上述 + `test_stage09_learning_loop.py` | **17 passed** | 本地输出 |
| 全量 `pytest -q`（R1/R2 前） | 1191 passed / 6 skipped / 0 failed / 559.65s | 上一轮 `test-results/phase09/full-pytest-final.log` |
| 全量 pytest（R1/R2 后） | **未运行**（交接要求停止长任务） | 新 Agent 稳定后必须重跑 |
| 前端 `node scripts/test.js --frontend`（上一轮） | 77/77 | 上一轮证据；R1/R2 未改前端核心，但未重跑 |
| R3 UI | 无新版浏览器验收；仅旧版基线截图 | `docs/redesign/第二轮整改/R3_证据/course/` |
| R1 审核真实 API | 602 calls；prompt 713,515 / completion 317,862；金额 unknown | `.tmp/ai-content/calls.jsonl`（purpose qa2:） |

## 2. 审核质量证据

- `backend/xueya/data/redesign/audit/audit-v2-exam408.json`：408 题 221/108。
- `audit-v2-courses.json`：课程 406/116。
- `audit-v2-ai-exam.json`：AI 卷 26/21；整卷不可用。
- `audit-v2-r4-comprehensive.json`：7 综合候选 3/4。
- `R1_质量统计.json`、`R1_分层抽检.json`（seed `qa-v2-stratified-20261213`；40 单选+7 综合）。
- 已知错误原题：`audit/legacy-v1/original-exam408-generated.json`；修订版为当前 `exam408-generated.json` 中 s001/s018/s027。
- 回归测试覆盖：旧错误拒绝、修订通过、结构检查（内嵌选项/未落实解释）、gate 发布/隔离/哈希、版本保留。

## 3. 已知 Bug / 未验证（按优先级）

1. **标准卷不可生成**：R1 gate 后综合题槽位不足；`create_standard` 返回 409 gaps（41/44/45/46/47 等）。不是代码 bug，是 R4 内容缺口。
2. **课程源 subject 缺失/导入脚本**：course JSON 题目无 subject/topic/courseId；apply 时曾写出空 subject，导致 gate/池为零；delivery DB 已手工按 node/course 修复，但 `apply_question_audit.py` 仍需正式继承 DB 当前版本 metadata，且 `import_redesign_content.py` 新导入应对齐。
3. **content hash 含 metadata**：source/DB/sourceRef 差异可能造成 gate 误判；后续统一 canonical hash。
4. **`/nodes/{id}` questions 恒空**：SQL 未 SELECT `q.visibility`；UI 应改用 `/courses/{id}/questions` 按 nodeId 过滤，或修 SQL。
5. **收藏/考频**：catalog 节点收藏 API 未接通；`syllabus_mappings` 为空；不得伪造收藏/考频。
6. **R3 UI 未实现**：当前仍是旧界面；两个 UI agent 只完成基线/调研，未写代码。
7. **AI 模板/旧卷**：旧 AI 卷整卷 rejected，模板 quarantine；`/exams/ai/templates` 应为空；不要用旧卷当 R5 证据。
8. **旧 standard 卷快照**：数据库有旧 v2 前试卷（题序/分值旧），不可当 v2 标准卷展示/验收。
9. **R4 extra 生成不完整**：只输出前 3 条候选、未写文件；没有可恢复的额外题目。
10. **全量回归未在 R1/R2 后运行**；新 Agent 必须在稳定点跑全量 + 前端。

## 4. 截图/证据位置

- R3 旧版基线：`docs/redesign/第二轮整改/R3_证据/course/基线-*.png`，baseline-report.json（无 console error/横向溢出）。
- R1/R2 报告：`docs/redesign/第二轮整改/R1_题库质量返工报告.md`、`R2_考试正确性报告.md`。
- 旧交付报告/截图：`docs/redesign/03_验收与记录/`（历史，不代表当前验收）。
- 新 Agent 必须补：新版课程书架/星轨展开前后/详情/练习作答前后/408首页/专项/考试整卷/报告/空态/错误态，1440/1664/1280 实际浏览器截图。

## 5. 安全/权限确认

- 正式 4173 未停；正式数据库未迁移；未 push main/强推；Git remote public，已确认上传内容不含密钥/私有 DB。
- 用户两个未提交前端文件未包含在 Agent commit；补丁在本地交接包。
- 真实 API 调用无金额返回，记录 unknown；无无界重试。
