# 00 · START HERE（新 Agent 唯一首要入口）

## 当前状态

- 项目：学涯 Copilot，第二轮质量整改 R1–R6 进行中，**未完成、未验收**。
- 交接分支：`handoff/xueya-r1-r6-20261213`
- 交接 commit：`交接分支 HEAD（在仓库执行 git rev-parse HEAD 确认，基线 c34c41e）`
- 交接前基线：`c34c41e`（R2 完成提交）；更早 R1 提交 `05816ce`。
- 工作区：Windows，仓库 `C:\Users\12638\Desktop\web`；正式服务 4173 未停、正式数据库未迁移；隔离数据目录为 `.tmp/delivery/db`（已被 .gitignore 排除，不在仓库）。
- 用户有两个未提交修改：`frontend/css/course-star-map.css`、`frontend/js/course-graph.js`。**不得覆盖/丢弃/直接混入提交**；补丁见本地数据包 `user-uncommitted.patch`，新设备需先应用或保留用户自己的版本。

## 必读顺序

1. `docs/学涯_第二轮整改包/学涯_第二轮整改包/00_执行总控.md`（第二轮整改最高优先级）
2. `01_题库质量返工与发布门禁.md`
3. `02_考试与内容建设.md`
4. `03_UI重构与视觉验收.md`
5. `04_验收与交接.md`
6. `05_核心页面参考.html` 与 references 截图
7. `docs/redesign/handoff/01_CURRENT_PROGRESS.md`（本文件之后）
8. `02_NEXT_TASKS.md`、`03_ARCHITECTURE_AND_DECISIONS.md`、`04_ENVIRONMENT_SETUP.md`、`05_DATA_AND_CHECKPOINTS.md`、`06_TESTS_AND_KNOWN_ISSUES.md`
9. `docs/redesign/第二轮整改/R1_题库质量返工报告.md`、`R2_考试正确性报告.md`
10. 上一轮交付报告 `docs/redesign/03_验收与记录/阶段02-09_自主开发报告.md`（历史，不是当前验收结论）

**不要从阶段 00 重新审计，不要重复重建已完成的 R1/R2 代码；从 02_NEXT_TASKS 的 P0 继续。**

## 当前最重要的任务（按依赖）

1. **补足 R4 综合题**：v2 蓝图 41–47 槽位（DS 13+10、CO 10+13、OS 8+7、CN 9）当前通过审核的不足，标准卷会正确返回 `EXAM_POOL_INSUFFICIENT`；先补题并通过 v2 审核，再做 R2 非空整卷验收。
2. **R1 拒绝题修复/隔离**：当前 408 专用 221/329、课程 406/522 通过；108+116 道已隔离，禁止直接改回 approved，必须重走 v2 审核。
3. **R3 UI**：当前 UI 仍是旧版；两个 UI Agent 只完成基线/调研，未写代码。按参考稿实现课程书架/星轨/详情/练习与 408/考试/报告。
4. R4 八门课程、R5 实时 AI 命题、R6 闭环（详见 02_NEXT_TASKS）。

## 恢复环境

```powershell
cd <repo>
# 需 Python 3.13.9 venv；已有 .venv 时直接用
$env:TEMP="<repo>\.tmp\pytest-temp"; $env:TMP=$env:TEMP
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
# 隔离数据目录从本地交接数据包恢复（见 05_DATA_AND_CHECKPOINTS）
# 启动（不要动正式 4173）
$env:XUEYA_DATA_DIR="<repo>\.tmp\delivery\db"
$env:PORT="4198"; $env:XUEYA_CATALOG_ENABLED="1"
.venv\Scripts\python.exe -m backend.xueya.server
```

## 从检查点继续

- R1 审核报告/检查点：`backend/xueya/data/redesign/audit/`（Git 已提交）
- R4 综合题候选：`backend/xueya/data/redesign/r4-comprehensive-candidates.json`（7 题，3 通过/4 拒绝；未合并题库）
- 课程目录：`docs/redesign/第二轮整改/课程大纲/`（八门 79 章/415 节点，仅有目录/来源，无正文/题目）
- 隔离 DB 一致性快照：本地数据包 `delivery-r1.sqlite`；Git 不存 DB
- 后台任务/子 Agent：已停止；无运行中的付费 API 批次；详见 05/06

## 禁止事项

- 禁止迁移/修改正式 `.xueya-data` 数据库、停止或改写 4173、公开部署、直接 push main、force push、改仓库可见性。
- 禁止提交 `.env`、密钥、私有数据库、用户资料、认证信息。
- 禁止覆盖用户未提交的 `frontend/css/course-star-map.css`、`frontend/js/course-graph.js`。
- 禁止把 R1 隔离题直接重新标为 approved；必须重新审核。
- 禁止用旧 10 分/旧蓝图试卷冒充 v2 标准卷；禁止用空卷/假数据/旧 AI 模板冒充实时生成。
- 禁止根据报告数量/测试数宣称教学质量或负责人验收。

## 下一步入口

直接执行 `docs/redesign/handoff/02_NEXT_TASKS.md` 的 **P0-1**；完成后按 P0-2 做 R2 整卷实测，再进入 R3/R4 并行。

