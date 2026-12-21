# 学涯 Copilot 独立问答审计与关键故障修复报告

2026-12-21。按用户最新要求，额度即将耗尽时优先部署已确认的关键修复并交还可用正式服务，暂缓余下全量验收。

## 实际链路

```mermaid
flowchart TD
  A[主助手真实点击] --> B[app.js 准备会话、范围、历史]
  B --> C[chat/plan 及 chat/quiz 业务预检]
  C --> D[chat-service.js /api/agent/stream]
  D --> E[app.py 账号、Token、考试与课程权限]
  E --> F[Agent.workflow / policy stream]
  F --> G{本地问候或工具决策}
  G -->|本地问候| J[SSE done]
  G -->|普通问题| H[DeepSeek 原生流式 Function Calling]
  H -->|直接答| I[SSE 正文]
  H -->|工具调用| R[ScopeAdapter 授权检索私有及公共资料]
  R --> S[查询 Embedding、向量和关键词检索、排序与证据校验]
  S --> T[第二轮模型生成]
  T --> I
  I --> J
  J --> K[浏览器流式渲染、会话历史及运行记录]
  X[小涯] --> Y[companion/stream]
  Y --> H
```

实际供应商为 OpenCode Go，端点 `https://opencode.ai/inference/go/openai/v1/chat/completions`，模型 `deepseek-v4.1-flash`，温度 0.2，普通模式明确禁用 thinking，开启思考后启用；主助手回答上限 3072 tokens，流式配置 300 秒。普通自动路由一次模型调用，本地问候零调用，资料工具路由通常两次。

## 已确认根因和修改

- 正式服务主线程通过 py-spy 连续捕获 `Database.all` → `CatalogRepository.node` → `catalog_api.nodes`。关联子查询对 3443 道题及 4196 条链接重复扫描。每个节点实测 1.40–1.54 秒，一批 12 节点约 17–18 秒。改用等价 DISTINCT JOIN，8 个真实节点结果一致，耗时 0.42–8.53 毫秒。问答期间预加载暂停发起新批次，结束恢复。
- 实际旧正式网页点击后学习计划预检等待 40.038 秒，SSE 请求发起后等待 137.505 秒；首个 workflow 在点击后 177.667 秒，180 秒内没有正文。旧 smoke 会替换两个真实预检并等待预加载，未覆盖这一问题。
- RAG 私有和公共课程轮流驱逐仅一个条目的缓存，冷构建同步占据事件循环。隔离修复允许两个范围在原总容量内留存、冷构建及 exact/lexical 转后台有界执行器、同请求同查询向量复用一次，最后取消者释放 Embedding 资源；无损双精度紧凑存储降低缓存占用。权限、来源版本、引用复核保留。
- 普通默认范围检索改为模型确实请求工具后才加载授权资料。问候/身份直接处理；普通回答不再自动追加建议模型调用。保留严格模式、明确资料范围、联网、考试及账号边界。
- 新增请求 ID 与逐阶段、逐轮模型及清理日志；Windows SQLite 临时目录指向工作区可写路径。UI/SW 版本更新为 `2026-12-21-qa-audit-1` / `xueya-public-shell-20261221-qa-audit-v1`。实际发现小涯悬浮按钮遮挡发送按钮，已在前端调整避让。

## 真实计时对照（秒）

| 场景 | 首正文/首字 | 完成 | 调用 |
|---|---:|---:|---|
| 上游直接冒泡排序 | 2.027 | 2.495 | 1 模型 |
| 上游直接快速排序思考 | 2.631 | 3.230 | 1 模型 |
| 旧服务空闲冒泡排序 | 5.637 | 6.167 | 1 模型 |
| 旧服务空闲快速排序思考 | 1.824 | 2.206 | 1 模型 |
| 旧服务真实预加载页面 | >180 | 未完成 | 首 workflow 177.667 |
| 旧正式 RAG | 26.186 | 28.566 | 2 模型、2 Embedding |
| 隔离 RAG 第一次 | 9.275 | 11.402 | 2 模型、1 Embedding |
| 隔离 RAG 第二次 | 7.948 | 10.081 | 2 模型、1 Embedding |
| 隔离小涯普通两次 | 1.603 / 1.280 | 2.464 / 2.182 | 各 1 模型 |
| 新正式真实点击问候 | 1.800 | 1.828 | 0 模型 |
| 新正式真实点击冒泡排序 | 2.830 | 3.379 | 1 模型、0 RAG |

正式冒泡排序请求 ID `60e288ba-c41e-4865-a06f-7eb9620b297b`。上下文 8.09ms，模型发起 16.88ms，首正文 1715ms，首 SSE 1719ms，模型释放 2189ms，完整 HTTP 清理 2195ms（相对后端收到请求）；1101 输入、60 输出 tokens。问候 `74ae82fe-88ba-41e6-beb1-adadbdeb1048` 0 模型，后端 95ms。正式页面两次均返回 answered，Service Worker 已控制页面并只有新 shell 版本。

RAG 两次隔离真实检索通过引用校验，retrieve 18.191s 降至 6.197/4.757s。真实私有+公共缓存从约 118MB 降为约 31.8MB，最大账户约36.3MB；再次读取约 171ms + 71ms。最终压缩版本已加载，正式 RAG 多轮及取消尚待重复验收。

## 验证和边界

前端全量 151/151，现代受控浏览器通过；后端专项 105 项、边界 61 项、RAG 扩展 104 项和最终向量 38 项通过（有重叠）。完整 Python suite 按用户最新额度指示中止于约 37%，有至少一项失败尚未分析。历史 browser/workspace/platform 三脚本存在旧选择器或关闭超时，保留没有修改预期。取消及异常恢复的完整正式页面验收暂缓；隔离有资源取消专项通过。

## 正式启用、回滚和合并影响

已使用 CLI 安全停止旧实例并通过项目启动器启动新正式实例，URL http://127.0.0.1:4173/ 。正式 instance ID `8c520c0e-c1fb-4f51-abe0-4519e4734c05` 。

文件主要涉及 `backend/xueya/{agent,app,provider,qa_latency,companion_api,catalog,rag_scope_adapter,rag_service,corpus_cache,embedding_cache,config,server}.py`，`frontend/js/{app,knowledge-base,study-companion,services/platform-client}.js`，`frontend/index.html`、`frontend/sw.js`、对应专项测试及 `scripts/codex_qa_audit.py`。共享 catalog SQL 只改查询计划，维持原权限及返回值；不改变学习计划/题库业务规则。

本地检查点 `.xueya-backups/codex-qa-checkpoint-20261221-122201` 含原 HEAD、原跟踪文件二进制 diff 与未跟踪源码副本；正式数据完整备份 `.xueya-backups/codex-qa-final-pre-restart`（42 项，含数据库与原始文件 manifest）。回滚应先停止服务，在新目录验证备份/原代码再恢复服务，保留现有工作区，不强制覆盖用户修改。当前任务分支 `codex/qa-root-cause-audit` 基于实际运行的 e38871d；fetch 发现 origin/main 为 3eee18f 且有重叠文件，为保护既有大量未提交修改未进行合并。未提交或推送。

原始证据均在本机 `.tmp`：`codex-frontend-browser-before.json`、`codex-frontend-pyspy.txt`、`codex-qa-live-samples.txt`、`codex-qa-direct-before.json`、`codex-qa-backend-before.json`、`codex-rag-api-isolated.json`、`codex-qa-isolated-browser.json`、`codex-qa-isolated-lazy-browser.json`、`codex-qa-formal-final.json`；生产 `qa_request` 日志位于 `.xueya-data/launcher.err.log`。秘密不记录。
