# AI 问答外部服务状态与隔离测试控制（2026-12-19）

> 本文记录当前本机配置的**可用状态**（不包含任何密钥值）、图片问答/联网搜索的配置方法，以及后续隔离测试必须使用的出站保护。与 [最终验收报告](../学涯Copilot_AI问答重构_最终验收报告.md)、[交付收尾报告](../学涯Copilot_AI问答重构_交付收尾报告_2026-12-19.md) 配套。正常业务运行时不受隔离 guard 影响。

## 1. 当前可用状态

以下判断来自 `load_config()` 的布尔能力检查与隔离实测；没有为了判断状态而调用未授权服务。

| 能力 | 当前状态 | 说明 / 触发条件 | 必要配置 |
|---|---|---|---|
| 主文本问答 | **可用（已使用）** | `deepseek-v4.1-flash` via OpenCode Go；本轮真实验收仅授权此模型 | `.env` 的 `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL` |
| 深度思考 | **已验证支持并启用** | `AI_THINKING_CAPABILITY=enabled`；UI 开关默认关闭，仅显式开启时发送 `thinking enabled`；内部审核/规划固定关闭 | `AI_THINKING_CAPABILITY=enabled`（默认安全值为 unknown；仅在真实探测后设置） |
| Embedding | **已配置；本轮仅授权用于指南索引增量重建** | `RAG_EMBEDDING_*` 为 Moark `Qwen3-VL-Embedding-8B` / 4096 维。本轮用授权重建小涯指南索引：复用 101 条有效向量，只新增 39 条变更切片。正常服务的 RAG/指南语义检索按现有功能配置使用；隔离测试 guard 会清空并阻断。 | `RAG_EMBEDDING_PROVIDER=moark-qwen`、`RAG_EMBEDDING_MODEL=Qwen3-VL-Embedding-8B`、`RAG_EMBEDDING_API_KEY` 等；团队备用 `.env.team-embedding` 仅在非隔离且 `XUEYA_SHARED_EMBEDDING!=0` 时使用 |
| 联网搜索（Tavily） | **已配置但本轮未执行真实调用** | 当前 `TAVILY_API_KEY` 非空；只有请求显式 `webSearch=true`、非 strict、非私密/空查询且已通过授权网关才可检索。UI 默认关闭；strict 优先并跳过联网。本轮真实测试仅在隔离环境把 key 清空，验证了“未配置→不检索、诚实提示”的失败路径。 | `TAVILY_API_KEY=<你的 Tavily key>`；留空即禁用：返回“联网搜索服务未配置”，不会发外部请求 |
| 图片问答 | **当前不可用（诚实门控）** | 隔离实测 `POST /api/learning/chat/respond` → HTTP 400 `IMAGE_MODEL_NOT_CONFIGURED`。`image_model=mimo-v2.6-flash` 但 `IMAGE_API_KEY`、`IMAGE_BASE_URL` 为空；主文本模型不支持图像，不能把图片提问发给文本主模型。 | 显式配置独立视觉 provider：`IMAGE_BASE_URL`、`IMAGE_API_KEY`、真正支持视觉的 `IMAGE_MODEL`，重启后验证；不要复用主文本 provider 的 key/base 自动推断 |
| OCR / Rerank | 未在本轮授权范围内调用 | 隔离测试中由 guard 清空并阻断；正常服务配置见 `.env` 中 `RAG_OCR_*`、`RAG_RERANK_*`。未做真实 OCR/重排验收。 | 按需设置 `RAG_OCR_API_KEY` / `RAG_RERANK_API_KEY`、模型与 endpoint；未授权时不要调用 |

**未获授权时不调用**：隔离验收/测试一律使用下一节的 guard；除本轮明确授权的指南 embedding 增量重建外，没有新增 Embedding、Tavily、OCR、其他文本模型调用。

## 2. 隔离测试外部 API 控制

### 2.1 使用方式

- 隔离 pytest：
  ```powershell
  .venv\Scripts\python.exe -m scripts.check_isolated pytest -q [测试路径...]
  ```
- 隔离服务（真实浏览器手工验收时）：
  ```powershell
  .venv\Scripts\python.exe scripts\run_isolated_server.py --port 4199 --data-dir .acceptance\data
  ```
  `--data-dir` 请使用一次性目录；验收结束后停止服务并删除该目录。**不要用于生产服务**。

### 2.2 guard 做了什么

入口：`scripts/check_isolated.py` 的 `isolate()`（仅影响当前 Python 进程，不修改 `.env`）。

- 清空当前进程的凭据环境变量：`DEEPSEEK_API_KEY`、`DEEPSEEK_SESSION_ID`、`AUDIO_API_KEY`、`IMAGE_API_KEY`、`RAG_EMBEDDING_API_KEY`、`RAG_OCR_API_KEY`、`RAG_RERANK_API_KEY`、`TAVILY_API_KEY`、`OPENAI_API_KEY`。设为空字符串，使 `load_config()` / `configured_service()` 的 `.env` 合并不回填这些凭据。
- 设置 `XUEYA_SHARED_EMBEDDING=0`，阻止在 embedding key 为空时回退读取 `.env.team-embedding`。
- 关闭自动导入：`XUEYA_AUTO_IMPORT_DEMO=0`、`XUEYA_AUTO_IMPORT_STACK=0`、`XUEYA_AUTO_IMPORT_CORPUS=0`；保留旧数据标志 `XUEYA_PRESERVE_LEGACY_DATA=1`。
- 出站保护（fail-closed）：
  - `httpx` 的 `HTTPTransport` / `AsyncHTTPTransport` 非回环 URL 在发请求前抛 `UNMOCKED_EXTERNAL_HTTP_BLOCKED`；
  - `urllib.request.urlopen` 非回环 URL 抛 `UNMOCKED_EXTERNAL_HTTP_BLOCKED`；
  - `socket.getaddrinfo` 非回环主机名抛 `UNMOCKED_EXTERNAL_DNS_BLOCKED`；`socket.socket.connect/connect_ex` 非回环地址抛 `UNMOCKED_EXTERNAL_SOCKET_BLOCKED`，覆盖绕开 httpx/urllib 的客户端。
  - 只允许回环/本机未指定地址（`127.0.0.0/8`、`::1`、`localhost`、`0.0.0.0`、`::`）用于本地测试服务；`httpx.MockTransport`/ASGI 测试传输不经过 socket，继续可用。
- 不会删除数据、不会改生产库；默认数据目录必须由调用方指定为一次性目录。

### 2.3 已验证的证据

- `tests/python/test_isolated_external_api_control.py`：子进程验证凭据清空、共享 embedding 禁用、外部 DNS / `httpx` / `urllib` / socket 均被阻断、loopback 连接仍可用；直接 pytest 与 `python -m scripts.check_isolated pytest` 均通过。
- 使用 `scripts/run_isolated_server.py` 启动隔离服务：`/api/health` 200；`/api/platform/rag/capabilities` 返回 `embedding=false, ocr=false, rerank=false`；测试后已停止并删除临时数据。摘要见 `test-results/final-acceptance-2026-12-19/isolated-guard-smoke.json`。
- 本轮曾发现：旧的手写隔离启动只清了 Tavily，没有清 embedding，导致小涯指南混合检索触发 5 次未授权 Moark embedding；现已由上述 guard 覆盖并补测。授权重建指南索引是显式例外，不使用 guard，仅调用必要 embedding，并通过增量构建复用旧向量。

### 2.4 指南索引的授权增量重建（例外，不经过 guard）

在**获得明确 embedding 授权**后，从仓库根目录执行：

```powershell
.venv\Scripts\python.exe scripts\build_system_guide_vectors.py --guide-dir docs\guide --out materials\system-guide
.venv\Scripts\python.exe scripts\build_system_guide_vectors.py --check
```

- 默认（不带 `--force`）按 `contentHash` 复用已有向量，只为新增/变更切片调用 embedding；2026-12-19 这次结果：`reused 101 / new requests 39`，共 140 切片；`--check` 通过。
- 不要为普通隔离测试运行该命令；它不属于 `check_isolated` 保护范围。重建前备份在 `test-results/final-acceptance-2026-12-19/rollback/system-guide-before-rebuild/`。

## 3. 与指南、代码的关系

- 用户指南已应用 6 篇更新（`docs/guide/`），其索引已随本次授权重建；指南正文与索引一致（`test_committed_vectors_match_docs` 通过）。
- 运行状态与配置说明以本文和用户指南为准；代码入口：`backend/xueya/config.py`（模型/图片/联网配置）、`backend/xueya/rag_http.py`（embedding/OCR/rerank）、`backend/xueya/web_search.py`（Tavily）、`backend/xueya/chat_attachments.py`（图片门控）、`scripts/check_isolated.py`、`scripts/run_isolated_server.py`。
