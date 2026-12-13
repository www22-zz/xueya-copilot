# 课程大纲（R4 / task-6）

状态：**outline_ready**（教学目录与来源登记完成；未生成题目、未写 content JSON、未发布、未 commit）。
范围：八门课程的版本化教学目录 + 公开来源许可登记。独占目录，不修改 backend/frontend/tests。

## 文件
| 文件 | 说明 |
|---|---|
| `sources.json` | 全局来源与许可登记（35 条，含 URL / publisher / 版本 / 访问日期 / 许可状态 / 使用边界 / 证据） |
| `SOURCES.md` | sources.json 的人读表格（自动生成） |
| `courses/01-data-structures.json` | 数据结构（408） |
| `courses/02-computer-organization.json` | 计算机组成原理（408） |
| `courses/03-operating-system.json` | 操作系统（408） |
| `courses/04-computer-network.json` | 计算机网络（408） |
| `courses/05-database.json` | 数据库（通用） |
| `courses/06-machine-learning.json` | 机器学习（通用/前沿） |
| `courses/07-deep-learning.json` | 深度学习（通用/前沿） |
| `courses/08-ai-agent.json` | AI Agent（前沿） |
| `schema.json` | 课程目录 JSON Schema（可机读） |
| `validate.py` | 校验脚本（仅用 Python 标准库） |
| `SUMMARY.md` | 八门差异、现有 4 门缺口、优先补题建议 |

## 课程 JSON 结构（v1.0.0）
```
id, name, nameEn, version, generatedAt, status, scope[], description, audience,
prerequisites[], sources[], exam408{}, chapters[], stats{}, gaps{}, handoff{}
chapters[]: id, title, order, prerequisites[], scope, summary, exam408{covered,points,note}, nodes[]
nodes[]: id, title, level, kind, summary, sourceRefs[], recommendedTypes[]
```

词表（`validate.py` 强校验）：
- `level`：L1 概念与直观；L2 原理/推导/代码/误区；L3 综合应用与实践。对应《内容建设与审核标准》的三层学习内容。
- `kind`：concept 概念 | method 方法与推导 | tool 工具/框架/协议实现 | practice 练习与实践（扩展课据此区分概念与工具实现）。
- `scope`：408 | 通用 | 前沿（章节级；课程级为数组）。
- `recommendedTypes`：single 单选、multiple 多选、boolean 判断、fill 填空、short 简答/计算/综合、code 代码阅读或编程。与平台 `catalog_import.py` 的题型词表一致；本目录不生成题目，只给题型建议。
- `licenseStatus`：authorized | public_domain | cc | reference_only | index_only | unknown（含义见 sources.json）。

## 来源与许可规则
1. 参考目录不等于复制许可。授权不明只索引：不复制教材/课件/习题/图，不用其原文改写冒充原创。
2. CC 来源（MIT OCW / 6.S081 / d2l / ReAct）按具体条款署名并共享；本项目只参考章节组织与概念，不整段搬运。
3. 商业教材与课程站点（408 官方大纲、Kurose、CS:APP、db-book、CS229、CS231n、CMU 15-445 等）一律 `reference_only`：只做书目、链接与原创转述。
4. 官方大纲本身是出版物：只核对范围与章节映射，不复制正文与题型示例；结构核对另用公开索引页（`index_only`）。
5. 快速变化领域（AI Agent）区分通用概念与具体工具版本，协议/论文引用原始来源；不把某厂商当前接口写成普遍定义。

## 版本策略
- 课程目录版本 `2026.12-r4.1`；来源登记 `registryVersion: 2026.12-r4.1`；访问日期统一 2026-12-13。
- 变更目录结构时递增课程文件内 `version`，并在 `handoff.versionNotes` 记录；来源新增/改状态时同步 `sources.json` 与 `SOURCES.md`。

## 校验
```powershell
python docs/redesign/第二轮整改/课程大纲/validate.py
```
校验：字段完整、id 唯一、8–14 章、40–100 节点、sourceRefs 必须命中本课程 sources 与全局登记、词表合法、order 连续、408 课程必须给出考纲覆盖与缺口。

## 交接边界
- 本目录只产出目录与来源，不含题目与正文，不改变任何运行时数据。
- 后续内容建设按 `handoff.nextSteps` 逐门执行：先审目录与来源 → 再写 L1/L2 → 配题（每叶节点 ≥3 题）→ 审核 → 发布门禁。
- 现有 `backend/xueya/data/redesign/courses/*.json` 未被修改；`legacyMapping` 字段给出旧 sourceRef 到新来源 id 的映射建议。
