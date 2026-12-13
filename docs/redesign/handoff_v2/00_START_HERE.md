# 学涯 Copilot · 第二次跨设备交接（handoff_v2）

生成时间：2026-12-13（Asia/Shanghai）
交接分支：handoff/xueya-r1-r6-20261213-v2
交接 commit：最终 commit SHA 见本文末尾（创建分支后由 lead 回填；GitHub 远程为 www22-zz/xueya-copilot）
上一轮交接基线：分支 handoff/xueya-r1-r6-20261213，commit c839a62c7ecefe35d947baaaec8ef035291d5838

# 00_START_HERE —— 下一台设备 Agent 的唯一入口

## 1. 你现在接手的是什么

这是学涯 Copilot（xueya-copilot）第二轮整改 R1–R6 的第二次跨设备交接。当前分支是从上一轮交接基线 c839a62 继续开发后的成果；**没有合并 main、没有 force push、没有重写历史**。仓库：https://github.com/www22-zz/xueya-copilot（public）。

本次交接是“安全暂停”而非“全部完成”：大部分功能/内容已完成并有真实证据，但仍有明确的收尾任务（见 02_NEXT_TASKS）。**不要从零重做审计、不要重复生成已存在内容、不要重复付费调用。**

## 2. 必读顺序

1. 本文（00）
2. 01_CURRENT_PROGRESS.md —— R1–R6 真实完成度与差异
3. 02_NEXT_TASKS.md —— 剩余任务、优先级、依赖、验收标准
4. 05_DATA_AND_CHECKPOINTS.md —— 数据库/题库/五套卷/检查点/防重复计费
5. 03_ARCHITECTURE_AND_DECISIONS.md、04_ENVIRONMENT_SETUP.md、06_TESTS_AND_KNOWN_ISSUES.md
6. 07_CONTINUATION_PROMPT.md —— 可直接粘贴给下一台设备 Agent 的续作提示词

上一轮文档仍在 docs/redesign/handoff/（保留不删，作为历史）；本轮新文档在 docs/redesign/handoff_v2/。

## 3. 当前最重要的事实

- **文本模型**：全部文本生成与审核使用 OpenCode Go 订阅的 `deepseek-v4.1-flash`（base https://opencode.ai/inference/go/openai/v1），客户端自动带 `x-opencode-session`。用户明确要求所有文本模型都用它。
- **MiMo 只做音频/图像**：TTS `mimo-v2.5-tts`（9 音色）、ASR `mimo-v2.5-asr`、图像理解 `mimo-v2.6-flash`；用户已充值，TTS/ASR/图像真实链路已验证通过。不要把 MiMo 用于任何文本生成/审核。
- **交付库**：隔离 SQLite 交付库，最后快照 SHA256 `d0117e9a41c3983da96356094e3389284ce7aa42d5202272b545c08cf6430fe3`；8 门课程、questions 1931、published 1809、quarantined 122、versions 4146、knowledge_nodes 489（leaves 413）。该快照在交接数据包 xueya_handoff_20261213_v2.zip 中；**GitHub 仓库不包含数据库**。
- **安全**：真实 .env、API Key、账号密码、生产/交付数据库不得上传 GitHub；只在私人数据包/本机传递。GitHub 只放代码、课程 JSON、审核报告、文档与证据截图（不含密钥）。
- **付费授权**：用户已授权真实付费 API 且无金额上限，但要求尽量节约；不要自动付费重试；记录每笔调用的 list_cost/allowance（Go 订阅 billed cost=0）。
- **未决/易重复计费项**：五套预生成卷中 paper-04 有一个 queued requestId（见 05）；paper-02 为 failed；paper-01/03 已成功。恢复前先读 05 的“防重复计费”与 manifest，不要重新发起已成功/失败卷的相同请求。

## 4. 接手后的最短路径（建议 10 步）

1. 阅读本目录文档，确认分支/commit 与本文一致。
2. 按 04 恢复环境：Python venv、Node、.env（用户私密提供，勿从仓库拿）、交付库快照。
3. 启动本地服务，做一次冒烟：书架 8 门课程、408 首页、标准卷生成、学习闭环错题本、编程实战、实时 AI 卷列表。
4. 运行 `pytest -q` 全量（当前上一次全量 1245 passed / 19 skipped；最新 R6/R5 补丁后尚未全量重跑，必须补跑）。
5. 读 02 的任务列表，按优先级执行；优先“全量回归 + R1 leftover 集成 + pregen 剩余卷”，其余内容扩展次之。
6. 任何新增题目/内容必须走 v2 门禁（结构→确定性→独立求解→语义/教学复核→publication gate），不得手写 approved。
7. 任何数据库写入前用 SQLite Backup API 备份；交付库只通过隔离副本/脚本写入，不直接改 .xueya-data。
8. 任何真实 API 调用前先看 05 的请求台账与缓存，避免重复付费。
9. 每完成一个可验收单元即提交并更新 05 的数字；**部分完成不要标 complete**。
10. 推送用新分支/PR，不合并 main、不 force push。

## 5. 已知最重要未完成项（详见 02）

- 最新 R6 exam408 复练修复（catalog.py + practice-view.js + 7 新测试）已通过针对性测试与 31/31 浏览器证据，但**尚未跑全量 pytest**。
- R1 剩余隔离题第二批：15 道 408 已 approved 但**未集成**；20 道课程候选**未审核**；1 道 rejected。
- 五套预生成 AI 原创卷：**2/5 成功**（paper-01、paper-03），paper-02 failed，paper-04 仅 queued request，paper-05 未开始；后台进程已停止。
- 408 专项题库距建议 1020 道仍有差距（当前 exam408 已发布 375）。
- 课程/内容深度可继续（8 门课程已达每叶 ≥3 题的最低验收，但部分新课程实践深度可加强）。
- TTS/ASR/图像已通，但长音频/噪声/真实拍照题未测；ASR 只用 1 条合成语音验证。

## 6. 交接 commit 与分支（待回填）

- 分支：handoff/xueya-r1-r6-20261213-v2
- 最终 commit SHA：**（以 push 后远程 SHA 为准，见最终回复/本文末节）**
- 远程核验方式：`git ls-remote https://github.com/www22-zz/xueya-copilot.git refs/heads/handoff/xueya-r1-r6-20261213-v2`
