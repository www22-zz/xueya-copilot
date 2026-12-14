# 02 · 可执行剩余任务清单（按依赖/优先级）

> 不要重新规划整个项目；按本清单从 P0 开始。所有内容发布必须先过 R1 v2 gate；所有正式环境操作禁止。

## 依赖图

```
P0-1 补齐 v2 综合题（R4） ──> P0-2 R2 47题非空整卷验收
P0-3 R3 UI（课程/星轨/详情/练习 + 408/考试/报告）──> P0-4 R3 多分辨率/完整流程截图
P1 四门基础课内容完善 ──> P1-2 408 题库扩充 ──> P2 八门课程
P2 R5 实时 AI 命题 ──> P2-2 编程实战
P3 R6 统一错题/掌握画像/资料融合/复练/全量回归
```

## P0-1 补齐 v2 标准卷综合题（最高优先级，解锁 R2）

**目标**：7 个槽位各至少 1 道通过 v2 审核、分值精确：41 DS13、42 DS10、43 CO10、44 CO13、45 OS8、46 OS7、47 CN9。题目必须原创、题干完整、parts 分值和精确等于槽位、reference 可复核、无歧义。

**现状**：
- 已通过候选 3 道：`r4-408-c41`（DS13）、`r4-408-c42`（DS10）、`r4-408-c45`（OS8），在 `backend/xueya/data/redesign/r4-comprehensive-candidates.json`，报告 `audit-v2-r4-comprehensive.json`；**尚未合并**。
- 仍需 4 道：c43 CO10、c44 CO13、c46 OS7、c47 CN9（旧候选被拒，原因见报告）。
- 生成脚本 `scripts/generate_r4_comprehensive.py`（7 槽位）和 `scripts/generate_r4_extra.py`（4 个失败槽位变体；上次只生成前 3 条且未写文件，不完整）。

**执行建议**：
1. 先单独把已通过 3 道按 `audit-v2-r4-comprehensive.json` 中记录追加到 `exam408-generated.json`（当前 source file 已有 329 题，追加后 332；不要覆盖原题）。
2. 对 4 个缺口槽位用更小批次（每槽 1-2 题）重新生成，题干显式写明所有计算约定/假设，禁止“若/可能/取决于”分支；每题只生成一个明确任务。可复用 `scripts/generate_r4_extra.py`，但必须把结果写入 JSON 并逐题审核。
3. 审核命令（真实 API；审核门禁不通过不得加入）：
```powershell
python -m scripts.audit_questions_v2 --source custom --file <candidates.json> --batch-size 2 --workers 2
```
审核报告会写 `backend/xueya/data/redesign/audit/audit-v2-latest.json`；按槽位检查 approved。
4. 通过题写入 `exam408-generated.json`，用 `scripts/apply_question_audit.py`（source=bank, data-dir=.tmp/delivery/db）发布；gate 已开，无需重复 set。
5. 验收：`CatalogExamService.create_standard` 返回 47 题/150 分；41-47 分值/科目完全符合 v2 蓝图；不得重复题；随后按 P0-2 实测。

**避免错误**：
- 不要用旧 10 分综合题机械缩放到 13/8/7/9；不要复用被隔离的旧卷。
- 不要绕过 gate 直接手写 `review_status='approved'`；content hash/publication 必须由 apply 脚本生成。
- 题目 subject/topic 必须与槽位一致；parts 分值和必须精确。
- 不要一次生成 7 题全部塞给模型；复杂题质量优先，小批/单题。

## P0-2 R2 47 题非空整卷验收

**前置**：P0-1 七槽位通过。
**目标**：在隔离 DB 创建 v2 标准卷；真实开考→保存→刷新→非空作答（40 单选 + 41-47 每小问文本）→交卷→报告；跨账号负例；截止前后边界。
**文件**：`backend/xueya/catalog_exam.py`、`catalog_api.py`、`tests/python/test_stage06_catalog_exam.py`。
**命令**：启动隔离服务；用测试账号通过真实 HTTP/浏览器；记录 API 返回。不要用空卷报告。
**验收**：题号1-40/41-47、分值、科目、答案隔离、重复提交幂等、报告总分守恒；把真实 JSON 截图/日志存 `docs/redesign/第二轮整改/R3_证据/考试/` 或 R2 证据目录。
**避错**：`spaceFetch` 可能丢失 409 gaps body；用 raw fetch + token。旧 standard 试卷快照不可当 v2 验收。

## P0-3 R3 UI 重写（课程与 408/考试/报告）

**现状**：未实现，旧 UI；基线截图在 `docs/redesign/第二轮整改/R3_证据/course/`。只允许改：
- `frontend/js/course-center.js`、`frontend/css/course-center.css`
- `frontend/js/exam408-center.js`、`frontend/css/exam408-center.css`
- 可新增 `frontend/js/course-star-map.js`、`frontend/css/course-star-map-v2.css`；新增文件需在 course-center.js 动态注入。
**禁止**：改 `frontend/index.html`、`frontend/js/app.js`、用户未提交的 `frontend/js/course-graph.js`/`frontend/css/course-star-map.css`、无关模块。
**验收**：参考稿 05；书籍封面/书脊线稿；知识星轨逐层展开（初始根+一级，点击章/叶展开，星空/曲线/缩放/拖动/搜索/定位/收藏/掌握，禁止静态全展开网格）；详情 760-920px 弹窗；练习三栏+多题型/提交后解析；408 四入口/年份二级/专项四科树/沉浸考试+答题卡+真实报告；1440/1664/1280 实际浏览器截图，含展开前后、详情、作答前后、长题、空态/错误态。
**已知后端问题（需修或前端规避）**：
- `/nodes/{id}` questions 空：SQL 未 SELECT visibility，修 `catalog.py` 或改用 `/courses/{id}/questions` 按 nodeId 过滤。
- catalog 收藏无 API；不要伪造收藏，可展示空态/明确未接通。
- `syllabus_mappings` 为空，408 考频筛选不得造假。
- `spaceFetch` 丢失 409 body；考试缺口需 raw fetch。
- Playwright TEMP 指向仓库内（如 `.tmp/r3-ui-temp`），否则 EPERM。

## P1-1 四门基础课内容完善（R4）

**文件**：`backend/xueya/data/redesign/courses/*.json`；目录依据 `docs/redesign/第二轮整改/课程大纲/courses/01-04*.json`。
**优先**：OS 补虚拟内存/文件/I/O 三章；CN 补组帧/随机访问 MAC/CSMA/CA/VLAN/STP/海明码；CO 补校验码/乘除/控制器/机器级表示；DS 补并查集/KMP nextval/外部排序等。
**质量**：真实来源/许可；复杂知识点 L1/L2/L3、公式/推导/实例/误区；叶节点≥3 道针对性题，题型不能清一色单选；AI 生成后必须 v2 审核+导入；未通过不发布。
**避免**：不要机械每章6点；不要把完整课程额外内容标408；不要用旧 750 未审核题冒充。

## P1-2 408 题库扩充与五套 AI 预生成卷（R4/R5）

- 目标建议：单选 DS250/CO250/OS200/CN180；综合 40/40/35/25；但以通过新审核为准，不凑数。
- 先补 OS/CN/综合题；复用 `generate_exam408_bank.py` 的生成/审核逻辑，但必须走 `audit_questions_v2.py`，旧 v1 approved 不算。
- 五套预生成卷：每套 47 题、分科槽位、独立审核、整卷校验；统一模板/个人私有；不得复制旧模板；记录 API/token/未知费用。
- 真题：846 索引保留；授权不明不复制题面；137 verified_index 仅元数据；可作答真题=0。

## P2 R5 实时 AI 命题 + 编程实战

- 复用 platform JobQueue/账本/取消；用户 UI 触发→owner 幂等任务→蓝图→分批原创→独立审核→补缺→整卷校验→个人试卷→开考；实际阶段/真实完成数量查询；取消/恢复；失败原因；未完成不发布。
- 必须有真实 API 用户路径证据；离线脚本/预生成卷不能冒充实时。预生成入口保留并明确区别。
- 编程：编辑器/语言选择/参考实现/样例/隐藏测试/课程节点回跳；仅本机可信执行或真正隔离；公开不可信代码执行未证明前禁用；模型代码审查后才执行。

## P3 R6 学习闭环

- 统一旧错题本与新 catalog：权威数据源、场景维度、历史 ID、去重；作答/考试失分→错题/知识节点→L1/L2+来源→复练/编程→更新证据。
- 掌握画像只用真实证据；未练习显示未学习；运行中考试 AI 限制保持。
- 个人资料扩展/关联/解除/独立课程真实权限；A/B 负例。
- 最终全量回归、截图、报告、检查点。

## 每批完成记录

只记录：实际改动/commit、真实可用业务切片、测试命令与结果、证据路径、未完成/阻塞、真实 API 调用/token/金额（未知写 unknown）。不得自行签署负责人验收。
