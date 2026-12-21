# 学涯 Copilot · 交付收尾报告（2026-12-19）

对应上一阶段：[最终验收报告](学涯Copilot_AI问答重构_最终验收报告.md)。  
本次收尾范围：应用新版系统使用指南并用**已明确授权的 Embedding**增量重建小涯指南索引；增强隔离测试外部 API 控制；明确图片问答/联网搜索状态与配置；复核最终差异、数据保留与回滚准备。**未新增功能、未重构无关模块、未 commit / push / 部署。**

## 1. 结论

- **新版指南已应用**到 `docs/guide/` 6 篇；小涯指南向量索引已用**授权 embedding 增量重建**：`140 chunks / 17 documents`，**复用 101 条旧向量，仅重新计算 39 条变更切片**；`--check` 通过，`test_committed_vectors_match_docs` 通过。
- **隔离测试外部 API 控制已补齐**：`scripts/check_isolated.py` 现在会清空全部外部凭据、关闭共享 embedding 回退和自动导入，并在 httpx/urllib 之外增加 DNS/socket 层非回环阻断；新增 `scripts/run_isolated_server.py` 启动隔离服务；新增专项测试通过。
- **图片问答当前不可用**（实测 `IMAGE_MODEL_NOT_CONFIGURED`，需显式视觉 provider 配置）；**联网搜索配置已就绪但本轮未调用/未验证真实搜索**（Tavily key 非空；隔离测试中清空 key，验证了未配置时的诚实提示）。配置说明见 [AI问答外部服务状态与隔离测试控制](docs/AI问答外部服务状态与隔离测试控制.md)。
- **最终差异审计**：收尾前后无 tracked 删除；除 6 篇指南、2 个指南索引文件、`scripts/check_isolated.py` 的预期修改外，收尾前已有的修改/未跟踪文件均保留；本轮新增 3 个文件（隔离服务入口、隔离测试、状态文档）及 `.env.example` 的说明性修改；生产数据 `.xueya-data` 未被本轮写入，`.env` 本轮未改。回滚快照和步骤已写入 `test-results/final-acceptance-2026-12-19/rollback/`。
- 最终完整后端回归在隔离 guard 下运行，结果见第 6 节。

## 2. 应用新版指南与增量重建小涯索引（已获授权）

### 2.1 应用

- 授权来源：本轮用户明确“在获得明确的 Embedding 调用授权后，优先复用已有有效向量，仅重新计算必要的变更片段，确保小涯指南与当前系统功能一致。”
- 应用文件：`docs/guide/` 下 6 篇——`02-页面与路由目录.md`、`08-个人资料库.md`、`09-AI助手与主问答.md`、`13-桌宠小涯系统助手.md`、`14-常见问题FAQ.md`、`16-功能限制与未实现.md`；来自 `test-results/final-acceptance-2026-12-19/updated-guide-docs/`（已与归档副本逐字节比对一致）。
- 应用前的 `docs/guide` 17 篇与旧指南向量（131 切片）已备份至 `test-results/final-acceptance-2026-12-19/rollback/docs-guide-before-update/` 与 `rollback/system-guide-before-rebuild/`。

### 2.2 增量重建命令与结果

```powershell
.venv\Scripts\python.exe scripts\build_system_guide_vectors.py --guide-dir docs\guide --out materials\system-guide
.venv\Scripts\python.exe scripts\build_system_guide_vectors.py --check
```

- 未使用 `--force`；builder 按 `contentHash` 复用旧向量，仅对 39 个缺失切片调用已配置 Moark `Qwen3-VL-Embedding-8B / 4096 维` embedding。
- 实际输出：`reused vectors: 101 | to embed: 39` → `embedded 16/39 → 32/39 → 39/39`（3 批）；`build ok: 140 chunks, 17 documents, new requests 39, reused 101`；输出文件 12,571,939 bytes；`manifest.json` 的 `newEmbeddingRequests=39`、`reusedChunks=101`、`builtAt=2026-12-19T10:03:40Z`。
- `--check`：`check ok: manifest, identity, dimension, vectors, content hashes and docs coverage all match`。  
  日志：`guide-vector-rebuild.log`、`guide-vector-check.log`。
- 已复测：`test_committed_vectors_match_docs` 通过；指南/companion/本轮回归定向套件通过（日志 `guide-targeted-tests.log`，exit 0）。
- **授权范围**：仅此 39 个内容的 embedding 调用属于本轮明确授权；此前 5 次误触的 `moark-qwen-embedding` 仍是授权外事故（见最终验收报告第 3 节、`api-usage.json`），无法撤销。重建后未再调用任何外部服务；后续测试都在隔离 guard 下运行。
- builder 临时平台数据位于 `.tmp/system-guide-build`，不写入生产 `.xueya-data`；验证后临时目录已清理。builder 未打印 token 数，故本报告只记录可核验的切片数/批次数，不估算 token 费用。

## 3. 隔离测试外部 API 控制（已补齐并验证）

### 3.1 修改内容

- 增强 `scripts/check_isolated.py` 的 `isolate()`：
  - 清空 `DEEPSEEK_API_KEY`、`DEEPSEEK_SESSION_ID`、`AUDIO_API_KEY`、`IMAGE_API_KEY`、`RAG_EMBEDDING_API_KEY`、`RAG_OCR_API_KEY`、`RAG_RERANK_API_KEY`、`TAVILY_API_KEY`、`OPENAI_API_KEY`（空字符串覆盖 `.env`；含 `setdefault` 读取路径）。
  - 设置 `XUEYA_SHARED_EMBEDDING=0`，防止空 embedding key 时回退读取 `.env.team-embedding`（原 guard 缺少此防护，是实际漏洞）。
  - 同时关闭 demo/stack/corpus 自动导入并保留 legacy 数据标志。
  - 保留原 httpx/urllib 非回环拒绝，并补 **DNS/socket 层** 保护：`socket.getaddrinfo` 非回环主机名拒绝、`socket.socket.connect/connect_ex` 非回环地址拒绝（覆盖不经 httpx/urllib 的客户端）；只允许回环/本机未指定地址供本地 test server 使用。
  - 设置明确错误码：`UNMOCKED_EXTERNAL_DNS_BLOCKED`、`UNMOCKED_EXTERNAL_HTTP_BLOCKED`、`UNMOCKED_EXTERNAL_SOCKET_BLOCKED`。
- 新增 `scripts/run_isolated_server.py`：`--port 4199 --data-dir .acceptance/data`；先设置隔离数据/端口，再执行 `isolate()`，最后才导入并启动 `backend.xueya.server.serve()`。仅用于隔离验收，禁止用于生产。
- 新增 `tests/python/test_isolated_external_api_control.py`：子进程实测凭据为空、共享 embedding 禁用、外部 DNS/httpx/urllib/socket 均被阻断、loopback 仍可用。

### 3.2 验证结果

- 直接与 `python -m scripts.check_isolated pytest` 两种方式运行专项测试均通过。
- 用 `scripts/run_isolated_server.py` 启动隔离服务：`/api/health` 200；`/api/platform/rag/capabilities` 返回 `embedding=false, ocr=false, rerank=false`（见 `isolated-guard-smoke.json`）；测试后停止并删除临时数据。
- 之后的后端回归在 `python -m scripts.check_isolated pytest` 下运行，若仍有遗漏的外部客户端调用会 fail-closed。
- 说明：guard 是 Python 进程内测试防护，不替代生产安全配置；它不会修改 `.env`，也不阻止未调用 guard 的独立子进程**自行**访问网络（本仓库测试入口均通过 guard 或 mock transport）。授权重建指南索引是显式例外，不用 guard 运行，并只调用授权 embedding。

## 4. 图片问答与联网搜索：当前可用状态与配置

详见 [AI问答外部服务状态与隔离测试控制](docs/AI问答外部服务状态与隔离测试控制.md)。摘要：

| 能力 | 状态 | 配置/说明 |
|---|---|---|
| 图片问答 | **当前不可用**（实测隔离认证会话 POST `/api/learning/chat/respond` → HTTP 400 `IMAGE_MODEL_NOT_CONFIGURED`） | `image_model=mimo-v2.6-flash`，但 `IMAGE_API_KEY`/`IMAGE_BASE_URL` 为空；主模型为文本模型，不能混用。启用需显式配置 **面向视觉的** `IMAGE_MODEL` + `IMAGE_BASE_URL` + `IMAGE_API_KEY` 后重启；未获授权/未配置时不调用任何视觉/OCR 模型。 |
| 联网搜索（Tavily） | **配置已就绪，但本轮未发起真实搜索** | `.env` 的 `TAVILY_API_KEY` 非空；仅 `webSearch=true` 且非 strict、非私密/空查询时才允许联网；默认开关关闭；strict 优先并提示未联网。隔离测试清空 key：返回“联网搜索服务未配置”，`webStatus=failed`、无网页来源、模型如实拒绝编造实时信息。真实搜索质量/连通性未验收。 |
| Embedding | **已配置；本轮仅授权用于指南索引增量重建** | 正常 RAG/指南检索可按配置使用；隔离测试清空并阻断；重建 101 复用 + 39 新增。 |
| OCR / Rerank | 本轮未授权调用 | 隔离 guard 清空/阻断；生产配置按需在 `.env` 设置 `RAG_OCR_*`、`RAG_RERANK_*`。未做真实验收。 |

- 文档更新：新增 `docs/AI问答外部服务状态与隔离测试控制.md`；`.env.example` 增加 `TAVILY_API_KEY=` 模板与隔离测试注释（未改实际 `.env` 的 Tavily/图片/embedding 密钥）。
- 用户指南已同步说明图片/联网/深度思考/向量索引/隔离使用边界。

## 5. 最终差异审计、保留与回滚准备

### 5.1 改动核对（紧接收尾前快照）

- 快照：`test-results/final-acceptance-2026-12-19/rollback/git-status-before-closeout.txt`、`.../final-diff/`（当前 `git status`、`--name-status`、`--stat`、完整 `working-tree.patch`、`diff-check.txt`）。数量核对：收尾前 67 项 tracked modified + 9 项 untracked；**最终（含启动器追加修复）78 项 tracked modified + 12 项 untracked**（较基线 +11 tracked：6 指南 + 2 索引 + 1 guard + `scripts/launch.py` + `quick_start.py`；+5 新未跟踪：3 新源码文档 + 收尾报告 + `tests/python/test_launcher_readiness.py`；`.env.example` 原本已是 M，另有内容说明性修改）。完整 tracked diff 为 `78 files changed, 3636 insertions(+), 982 deletions(-)`（含收尾前既有重构改动）。
- 收尾前 → 收尾后，tracked 状态仅这些文件发生变化（均为预期）：
  - `docs/guide/` 6 篇（应用指南）；
  - `materials/system-guide/manifest.json`、`vectors.json`（增量重建）；
  - `scripts/check_isolated.py`（增强 guard）。
  另有 `.env.example` 内容说明性修改（其此前已是 M）；新未跟踪 3 个源码/文档文件：`scripts/run_isolated_server.py`、`tests/python/test_isolated_external_api_control.py`、`docs/AI问答外部服务状态与隔离测试控制.md`。
- **无 tracked 删除**（`git diff --name-status` 无 D）；收尾前已有的其他 modified 文件、未跟踪文件（含用户原有改动、旧报告/架构文档、测试等）均保留，未整体 reset/checkout。仅对 `docs/guide` 做过“恢复旧版→应用新版”的有意操作，旧版可回滚。
- 本轮收尾新增的临时脚本（`.tmp_closeout_*.py` 等）与临时数据（`.tmp/isolated-closeout`、`.tmp/system-guide-build`、`.tmp/pytest-closeout`）已验证后清理；`.tmp` 中既有其它内容未动。
- **数据保留**：生产 `.xueya-data` 本轮最后写入时间仍为 16:50（收尾开始于约 18:00 之后，未写入）；`.env` 最后修改仍为 16:22（本轮未改）；未删除任何用户数据、旧备份或历史报告。仅读取 `load_config()` 做状态判断，未输出密钥。
- 收尾未 commit、未 push、未部署；当前工作树仍包含上一轮重构+本轮收尾全部改动。

### 5.2 回滚准备

完整步骤见 `test-results/final-acceptance-2026-12-19/rollback/README.md`；要点：

1. 指南回滚必须“文档 + 向量”成对：复制 `rollback/docs-guide-before-update/*.md` → `docs/guide/`，复制 `rollback/system-guide-before-rebuild/*` → `materials/system-guide/`，再跑 `--check`。或 `git checkout -- docs/guide` 后恢复旧向量。
2. 隔离 guard 回滚：复制 `rollback/check_isolated.py.before` → `scripts/check_isolated.py`；复制 `rollback/env.example.before` → `.env.example`；删除新增的 `scripts/run_isolated_server.py`、`tests/python/test_isolated_external_api_control.py`、`docs/AI问答外部服务状态与隔离测试控制.md`。
3. 仅回滚指南、保留 guard：只做第 1 步。
4. thinking 配置回滚：从本机 `.env` 删除 `AI_THINKING_CAPABILITY=enabled` 并重启（能力回到默认 unknown；此前旧值不存在）。不要在仓库/报告中复制 `.env`。
5. **不要 `git reset --hard` / `git clean -fd`**：会丢失用户原有未提交改动/未跟踪交付文档；按上面备份和 `final-diff` 快照逐步还原。

## 6. 最终测试结果

- **完整后端回归（在隔离 guard 下，最终状态，含启动器修复与新增 3 项启动器测试）**：1346 passed / 7 skipped / 0 failed（595.65s，约 9 分 55 秒，隔离 guard 下）  
  日志：`test-results/final-acceptance-2026-12-19/backend-pytest-closeout.log`（命令：`python -m scripts.check_isolated pytest -q --tb=short -rf`，另设 `COMPANION_SKIP_REAL_EMBED=1`）。
- 演进记录：收尾前完整后端 `1342 passed / 7 skipped`（`backend-pytest.log`，1078.56s）；指南+guard 收尾后 `1343 passed / 7 skipped`（`backend-pytest-closeout-before-launcher.log`，606.76s）；加入 3 项启动器就绪测试后，首次全量出现过 1 项现有启动器测试的桩兼容失败（`backend-pytest-closeout-failed-launcher-test.log`），修复后最终为 **1346 passed / 7 skipped**。收尾未改前端代码，完整前端仍为 `94 passed / 0 failed`（`frontend-test.log`，已重跑）。
- 指南/companion/guard 定向测试：`guide-targeted-tests.log`，exit 0（28 passed / 1 skipped，按进度点统计；skip 为需显式启用的真实 embedding 测试）。
- 索引校验：`guide-vector-check.log` `check ok`；`test_committed_vectors_match_docs` 通过。
- 隔离 guard 专项：`tests/python/test_isolated_external_api_control.py` 通过；server smoke 见 `isolated-guard-smoke.json`。
- 启动器就绪重试测试：`tests/python/test_launcher_readiness.py` 3 passed（直接与 guard 下均通过），日志 `launcher-readiness-tests.log`；`quick_start.py --prepare`、`--verify` 对 4173 现有服务均 exit 0。现有 `test_chat_experience::test_launcher_opens_globe_in_both_start_paths` 曾因测试桩只接受两参数而暴露 `wait_ready` 传 timeout 关键字不兼容，已改为两参数调用并在最终全量通过。
- 未新增真实外部服务调用：本轮仅授权的 39 切片 embedding 重建；全量测试在 guard 下完成，无 Tavily/OCR/其他模型调用。
- 说明：完整测试仍会有 7 个 skipped（需显式 opt-in 的真实外部集成/真实 embedding 测试；本轮不启用）。

## 7. 遗留、边界与说明

1. **图片问答**仍不可用，需按第 4 节配置独立视觉 provider；本轮未授权也未调用视觉/OCR 服务，未验证图片回答质量。
2. **联网搜索**密钥存在但本轮未执行真实 Tavily 查询；仅验证隔离空 key 路径、strict 优先与不编造。需要真实联网质量/连通性验收时，应另行授权并做小样本。
3. **旧向量索引不匹配**仍按设计需要用户手动“建立向量索引”（外部费用确认）；本轮没有重建任何课程/用户文档索引。
4. **严格模式 ASCII 紧邻引用**（如 `AVL[1]`）仍可能产生尾部重复引注，这是避免误改 C++ 下标的既有取舍；中文紧邻 `元素[1]` 已修复并有测试；`~~~` 非反引号围栏、带空格下标等仍是既有边界（契约已注明）。
5. 之前 5 次未授权的 `moark-qwen-embedding` 调用（170 tokens）与更早 1 次测试 embedding 事故仍如实保留在 `api-usage.json` 和最终验收报告中；本轮授权重建的 39 个切片不包含在前述 5 次内，另行记录于 `guide-vector-rebuild.log`。无法撤销历史调用。
6. 隔离 guard 是测试用进程内控制，不保护未使用 guard 的生产进程或独立子进程；正常服务仍按 `.env` 配置工作。`.env.example` 的 `AI_THINKING_CAPABILITY` 模板保持安全默认 `unknown`，本机实际 `.env` 已设为 `enabled`（已真实探测）。
7. 观察项：全新隔离账号页面控制台仍有非问答的 `/api/learning/space/catalog/*` 400 请求；本轮未归因/未修改，不影响 AI 问答验收。
8. 本轮没有对用户原有未提交代码做 reset 或清理；交付时建议先审阅 `final-diff/` 与报告再决定提交/部署。

## 8. 交付物索引

- 本报告：`学涯Copilot_AI问答重构_交付收尾报告_2026-12-19.md`
- 最终验收报告（含上一阶段全程证据）：`学涯Copilot_AI问答重构_最终验收报告.md`
- 状态与隔离控制说明：`docs/AI问答外部服务状态与隔离测试控制.md`
- 指南重建：`guide-vector-rebuild.log`、`guide-vector-check.log`、`guide-targeted-tests.log`
- 隔离 guard 证据：`isolated-guard-smoke.json`、`tests/python/test_isolated_external_api_control.py`、`scripts/check_isolated.py`、`scripts/run_isolated_server.py`
- 回滚快照与说明：`test-results/final-acceptance-2026-12-19/rollback/`
- 最终差异快照：`test-results/final-acceptance-2026-12-19/final-diff/`
- 先前验收证据：`browser-acceptance.json`、`api-usage.json`、`backend-pytest.log`、`frontend-test.log`、`screenshots/`


## 9. 追加修复：启动器误报“服务未能启动”（2026-12-19 18:25）

用户反馈启动器报“启动失败：服务未能启动…可能有其他程序占用了端口”（exit 1）。诊断与修复：

- **现场**：4173 端口的既有服务仍存活且 `/api/health` 返回 200（PID/instanceId 与 `.xueya-data/server.json` 一致，进程自 16:50 未变）；`quick-start.log` 在 18:25 两次“正在启动本地服务…”后失败。`launcher.err.log` 末尾是两次 `ANOTHER_PLATFORM_INSTANCE_RUNNING`；没有新服务成功启动的输出。
- **根因**：`scripts/launch.py` 用 1 秒超时的单次 `/api/health` 探活决定“服务是否已运行”；既有服务短暂繁忙/响应超过 1 秒时，启动器误判为未运行并尝试启动第二个实例；第二个实例因单实例锁退出（ANOTHER…），而启动等待循环在 `process.poll() is not None` 时立即 `break`，没有再次探测既有服务，于是误报失败。这是就绪探测的竞态/恢复缺口，不是端口被其它程序占用，也不是本轮重建指南索引造成的服务停止（服务 PID 始终未变）。
- **修复**（仅小范围）：
  - `scripts/launch.py`：健康探活超时 1s→2s；新增 `wait_ready(...)` 在决定重启前对既有服务最多等待 8s（重试）；新进程若提前退出（例如单实例锁竞争），重新探测已发布的既有服务最多 3s，健康则按“本地服务已经运行”成功打开浏览器，不再直接报失败。
  - `quick_start.py --verify` 同样使用 `wait_ready(timeout=8s)`。
  - 新增 `tests/python/test_launcher_readiness.py`（3 项：瞬时探活失败重试、超时返回 False、慢健康响应恢复）；直接与 guard 下均通过。
- **测试桩兼容修正**：首次把启动器改动并入全量时，已有 `test_chat_experience.py::test_launcher_opens_globe_in_both_start_paths[True]` 用 `lambda *a: True` 替换 `launch.ready`；`wait_ready` 传 `timeout=` 关键字导致该桩抛 TypeError 被既有 except 吞掉后走入重复启动分支。已把 `wait_ready` 改为以原有两参数调用 `ready(base, instance)`（保持生产超时默认 2s），现有测试与新增就绪测试均通过；失败日志留档 `backend-pytest-closeout-failed-launcher-test.log`。
- **复验**：18:27 起 `quick_start.py --prepare` 与 `quick_start.py --verify` 均 exit 0（既有服务被复用、首页检查通过、`/api/health` 200）；未停止/重启用户当前 4173 服务，未改用户数据。日志：`launcher-readiness-tests.log`、`launcher-fix-evidence.json`；回滚基线：`rollback/launch.py.before`、`rollback/quick_start.py.before`。如再遇到同类问题，重跑启动器即可；若需停止服务后再启动，使用项目既有 stop/start 命令并保留 `.xueya-data`。
- **数据/日志观察**：`.xueya-data/launcher.err.log` 中还有历史性 SQLite/请求错误片段；本次读取盘点确认当前生产库 `PRAGMA quick_check=ok`、`.xueya-data` 可写、`/api/health` 200、首页检查通过。它们不是本次启动器失败的直接原因，本次未修改生产库或历史日志；如 UI 后续仍出现保存失败，应另按数据库日志排查。
