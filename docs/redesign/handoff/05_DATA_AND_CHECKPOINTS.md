# 05 · 数据、检查点与恢复

## 1. 课程/题库权威文件（Git）

| 文件 | 内容/状态 |
|---|---|
| `backend/xueya/data/redesign/courses/data-structures.json` | 10 章/60 节点/180 题；源文件 review 已由 R1 apply 更新为 approved_v2/rejected_v2（122/58） |
| `.../computer-organization.json` | 7 章/42 节点/126 题（93/33） |
| `.../operating-system.json` | 6 章/36 节点/108 题（98/10） |
| `.../computer-network.json` | 6 章/36 节点/108 题（93/15） |
| `backend/xueya/data/redesign/exam408-generated.json` | 329 题；221 approved_v2 / 108 rejected_v2；含 previousVersions/audit 字段 |
| `backend/xueya/data/redesign/ai-exams/ai-exam-20261213-041205.json` | 旧 47 题 AI 卷，26/21，整卷 rejected_v2；模板已 quarantine，不发布 |
| `backend/xueya/data/redesign/r4-comprehensive-candidates.json` | R4 7 道综合候选（3 通过：c41/c42/c45；4 拒绝：c43/c44/c46/c47）；**未合并题库** |
| `backend/xueya/data/redesign/audit/*.json` | exam408/course/AI/r4 逐题审核证据、质量统计、分层抽检 40 单选+7 综合、旧版本归档 |
| `docs/redesign/第二轮整改/课程大纲/` | 八门目录 79 章/415 节点、35 来源、校验报告；**无正文/题目** |
| `docs/redesign/第二轮整改/R3_证据/course/` | 4 张旧版基线截图 + baseline report；无新版 UI 实现 |

数据库 gate 当前状态（delivery DB）：
- questions 851、question_versions 1884、audits 851、published 627、quarantined 224、courses 4、nodes 203、papers 11、attempts 331。
- 试题目录只返回 published；标准卷因综合题槽位不足返回 `EXAM_POOL_INSUFFICIENT`。

## 2. 不能提交到 Git 的数据（本地交接包）

路径：`C:\Users\12638\Downloads\xueya_handoff_20261213\`
- `delivery-r1.sqlite`：SQLite backup API 一致性快照（不是复制主文件）；SHA256 `fc02056da4593880698efc432177707b59e093c738e3bb29b41af98eaa7d0008`，6,959,104 bytes。含隔离测试账号/attempts，**不要公开上传**，仅可信传输。
- `delivery-state.json`：非敏感 DB 计数/课程/试卷概要。
- `user-uncommitted.patch`：用户对 `frontend/css/course-star-map.css`、`frontend/js/course-graph.js` 的未提交修改补丁，SHA256 `ba5352df61d0841ddf6162a990205340a589131b896bae59fded8f7e94504247`。
- `SHA256SUMS.txt`：上述文件 + 关键题库/审核文件校验值。

另：
- 原始修复前 DB 副本 `.tmp/delivery/backup-r1/workspace.sqlite`（本地，不在 Git）。
- 本地 AI 审核缓存 `.tmp/qa-audit/cache/`（内容 hash/阶段/model 绑定）；API 调用账本 `.tmp/ai-content/calls.jsonl`（purpose qa2: 602 次，prompt 713,515 / completion 317,862 tokens；金额 unknown）。新设备无需复制缓存即可从审核报告继续。
- R4 extra 生成曾启动但只输出 3 条候选且未写文件，**没有可恢复文件**；不要按“已完成”计。

## 3. 恢复命令

```powershell
# 1) 从本地包恢复隔离 DB（一致性快照）
New-Item -ItemType Directory -Force .tmp\delivery\db | Out-Null
Copy-Item C:\Users\12638\Downloads\xueya_handoff_20261213\delivery-r1.sqlite .tmp\delivery\db\workspace.sqlite
Remove-Item .tmp\delivery\db\workspace.sqlite-wal,.tmp\delivery\db\workspace.sqlite-shm -ErrorAction SilentlyContinue
# 2) 启动隔离服务（见 04）
# 3) 验证 gate/计数
.venv\Scripts\python.exe -X utf8 -c "from backend.xueya.database import Database; from backend.xueya.catalog import CatalogRepository; db=Database('.tmp/delivery/db/workspace.sqlite'); print(CatalogRepository(db).audit_gate_version())"
```

## 4. 避免重复生成/重复审核/重复计费

- 审核报告 `audit-v2-exam408/courses/ai-exam/r4-comprehensive.json` 已含 contentHash/verdict；先读报告，不要重新审全部。
- 审核缓存 key：content hash + audit version + model + stage；若内容不变可直接复用；若修改 prompt/options/answer/explanation/parts，必须新审核。
- R4 7 道候选已有逐题结果；先处理 4 道拒绝槽位，不要重新生成已通过 3 道。
- AI 调用账本记录在 `.tmp/ai-content/calls.jsonl`；无界重试已限制，重复调用前查 cache/报告。
- 旧 AI 模板不要再次审核/使用，直接重建新卷（旧卷已整卷 rejected）。

## 5. 恢复要求

- 恢复后先确认 gate=qa-v2.0、published/quarantined 计数、四门课程、审核报告一致。
- DB 快照只用于隔离开发；生产库/正式服务禁止导入。
- 用户补丁单独应用/确认，不得与 Agent 提交混在一起。
