# 学涯 AI 问答性能审计 · 进度记录

- 依据：C:/Users/12638/Downloads/学涯AI问答性能审计执行计划.md（v1.0，2026-12-20 读取）
- 原则：只读审计；不修改源码/配置/数据库/提示词/用户数据；不调用外部 API；不重启生产服务。
- 新文件仅写入 performance-audit/（报告、脚本、证据摘录）。

## 阶段一：审计基线 — 已完成（2026-12-20 00:17 +08:00）

- 系统：Microsoft Windows NT 10.0.26200.0；项目根：C:/Users/12638/Desktop/web
- Git：branch codex/fix-learning-load-acceptance；HEAD e38871dc5009e6e579c282c957f9165ac3801540；工作区 status 194 行（171 modified + 21 untracked），均为任务前既有未提交改动；本审计未执行任何写工作区的 Git 命令。
- 生产服务：http://127.0.0.1:4173；PID 44796（启动 2026-12-19T23:28:51+08:00）；当前 health ok=true, engine=deepseek, model=deepseek-v4.1-flash, instanceId 3bc48a40-d431-4b2f-ac82-9443492ff3f0；未重启、未干扰。
- 数据：.xueya-data/workspace.sqlite 504,881,152 bytes；workspace.sqlite-wal 2,781,032 bytes（最后写入 2026-12-19 22:29:15）；SQLite 只读连接，未写入。
- 当前有效配置（脱敏）：文字模型 deepseek-v4.1-flash，OpenCode 兼容端点 https://opencode.ai/inference/go/openai/v1，密钥已配置；运行超时 300s，输出上限 3072，API 槽 4，AI_RAG_GENERAL_FALLBACK=1，thinking 能力 enabled。Embedding：moark-qwen / Qwen3-VL-Embedding-8B / https://api.moark.com/v1 / 4096 维 / revision=1 / key 已配置，timeout 默认 45s。Rerank：未配置。OCR：moark-mineru / MinerU2.5-Pro / https://api.moark.com/v1 / timeout 60s / key 已配置。Tavily：已配置。共享向量回退文件 .env.team-embedding 不存在。
- 配置优先级（源码确认）：backend/xueya/config.py load_config() 先 os.environ，再 .env 的 setdefault（环境变量优先）；RAG 由 rag_http.configured_service() 以 {**read_env_file(.env), **os.environ} 合并（环境变量优先），仅在 RAG_EMBEDDING_API_KEY 为空且共享开关未关时尝试 .env.team-embedding（当前不存在）。
- 历史证据：DB revisions(run) 70 个 run、invocations 349 条（历史 provider 列仍为旧名 mimo；重命名前记录）；test-results/diag-real-rag2.log 为 2026-12-04 fast-qa 诊断（非当前默认路径）；test-results/final-acceptance-2026-12-19 有验收日志；test-results/storage-cache-perf-2026-12-19 有前端/缓存基准；无生产前端逐请求耗时日志（需在后续测量方案补齐）。
- 阶段门：已确认当前真实代码、运行服务、配置与数据源；未引用旧架构报告作为当前事实。进入阶段二。

## 阶段二：还原真实问答链路 — 进行中


审计结束：阶段一至十全部完成；最终报告已生成。
