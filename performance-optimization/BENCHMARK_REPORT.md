# 性能对比报告（performance-optimization/BENCHMARK_REPORT.md）

## 1. 口径与环境

- 日期：2026-12-20；Windows NT 10.0.26200.0；项目 C:/Users/12638/Desktop/web；Python 3.13.9（.venv，无 NumPy）。
- 主基准：performance-optimization/bench/benchmark_retrieval.py。临时目录 SQLite 合成语料：8 篇文档、696 来源、519 个 normalized 4096 维向量（519 个向量行由合成结果；前 518 个可匹配当前 identity 用于 exact，最后一个因 seeded 计数重复留作冗余，不参与 exact 结果），固定问题最小生成树与固定 query 向量；FakeEmbedding 不联网、可注入 delay；所有测量为单进程 in-process wall time（perf_counter）。
- 基线/优化均使用同一脚本、同一 synthetic corpus 与同一 frozen 结果；未优化 flags off 走 _search_uncached；优化 flags on 走 snapshot+parallel（query cache/connection reuse 未参与该 benchmark，另由隔离单测验证）。不同时间冷热缓存/机器负载会造成波动；首次 before 运行处于后台残留负载，只作 artifact 不用于主对比；主对比使用 after 与 before-fair（同一轮空载）。
- 该基准是**合成语料 + mock embedding**，不是真实模型/真实外部 API 性能；不能把 mock 结果当作端到端真实提速。真实模型/Embedding 耗时见历史生产审计（7~9s 本地、4~9s embedding、22~31s 模型），本次未授权未重测。
- 原始数据：performance-optimization/evidence/benchmark-before-fair-delay0.0.json、benchmark-after-delay0.0.json、benchmark-after-delay0.3.json、benchmark-before-delay-delay0.3.json、benchmark-before-delay0.0.json（加载中参考）与运行日志。

## 2. 主对比：热态本地检索（20 样本，embedding delay=0）

| 指标 | before-fair（flags off） | after（snapshot+parallel on） | 变化 |
| --- | ---: | ---: | ---: |
| 冷启动首次 search | 2517.77 ms | 2640.06 ms | +122.29 ms（+4.9%，首次构建快照开销） |
| 热态 P50 | 2427.22 ms | 509.35 ms | **-1917.87 ms（-79.0%）** |
| 热态 P95 | 2461.16 ms | 516.26 ms | **-1944.90 ms（-79.0%）** |
| 热态最短/最长 | 2377.66 / 2461.16 ms | 498.11 / 516.26 ms | — |
| DB 调用（SELECT+execute 包装计数）中位/每次 | 1235 | 4 | -1231（-99.7%） |
| 外部 embedding 调用/次 | 1 | 1 | 未变（此基准 embedding cache 未启用） |
| 冻结结果（4 条 source ID+分数） | 全部一致 | 全部一致 | frozen_stable=true |

- P50/P95 口径：20 次热态 search 的 wall time，不含合成语料构建（seed≈3.6~3.7s 单列，不属于请求耗时）。样本为单次同问题重复热态；n=20 仅该合成环境的重复测量，不是生产分布。
- 对照目标：热态 P50≤1s、P95≤2s 在此合成基准达到（509/516ms）；**不能据此宣称生产达成**，因为生产语料/公开库/请求链路（Agent.current_library、ScopeAdapter public、真实 embedding 4~9s）含额外工作，且优化默认未启用、生产未重启。
- 冷态略升 4.9%：首次构建需要 sources/vector 快照并校验，之后的同 scope 请求复用；冷启动未改善（如预期），生产需通过有界预热或首问冷态容忍，报告未隐藏此成本。

## 3. 并行化证据（fake embedding delay=300ms）

| 运行 | 热态 P50 | 相比同版本 delay0 的增量 | DB 调用/次 | frozen_stable |
| --- | ---: | ---: | ---: | --- |
| before + delay 0.3s（5 样本） | 2742.68 ms | +315.46 ms | 1235 | true |
| after + delay 0.3s（20 样本） | 648.13 ms | +138.78 ms | 4 | true |

- 解释：在 after 路径中 lexical 放有界线程池，与等待 FakeEmbedding 0.3s 并发；若完全串行应接近 +300ms，实测增量 +139ms（隐藏约 161ms，部分受 GIL/线程开销影响）；baseline 增量 +315ms 接近串行。证明存在真实重叠而非仅时间相加。embedding delay 是 mock 睡眠，不代表真实网络耗时；真实外部 4~9s 下 lexical≈0.4s 的隐藏收益最多约 0.4s，不能夸大。
- 并行路径结果与 baseline 冻结一致；延迟请求取消由 asyncio/future 取消测试覆盖（test_parallel_overlaps_lexical_and_embedding + 现有 RAG tests）。

## 4. Embedding 查询缓存与连接复用（隔离 MockTransport 单测）

| 验证 | 结果 |
| --- | --- |
| 同一 scope/identity/text 连续 2 次 query embed | MockTransport 仅 1 次；第 2 次 cache hit（stats hits=1） |
| 不同 query 文本 | 调用增至 2 次（不误命中） |
| 不同 user scope + 同文本 | 调用增至 3 次（跨用户隔离） |
| 5 个并发同 key | compute 只执行 1 次（single-flight） |
| reuse_http 连续 2 次 embed | _new_http_client 只创建 1 个 AsyncClient；aclose 释放 |
| 失败/取消 | 不写入缓存（单测/代码路径校验；错误不缓存、调用者取消 shield 不取消其他等待者） |
| 缓存命中是否外呼 | 否；cache get 在 post/invoke（API permit acquire）之前返回 |

这些是**调用次数与行为实测（mock）**，不是真实网络提速毫秒；真实连接池收益需授权探针。查询缓存 TTL/容量默认 600s/128，可通过环境变量调；无持久化、无原文保存。

## 5. 小涯增量流式与证据版本 fast path 验证

- 小涯一般问题：test_companion_stream_first_frame_before_generation_finishes 证明第一个 content 帧在 provider 被 gate 阻塞时即可被消费者读到（非完整答案后逐字播放）；集成 SSE 路由测试收到 ≥2 个 content 事件 + done；旧 JSON endpoint 同问题返回一致 reply；provider.calls==1、无重复答案。无真实模型/浏览器耗时数字（未授权真实 API；未跑浏览器）。
- 证据 fast path：集成 test_perf_flags_snapshot_parallel_evidence_and_stale_guard：首问/复问成功、snapshot hits>=1；在模型请求时删除来源后，answerStatus=stale、reason=STALE_EVIDENCE、旧正文未发布。证明回退完整校验可拦截变化；**每 chunk 减少的查询次数/毫秒未单独基准化**，仅源码与安全测试，不能报收益数值。
- 前端测试：scripts/test.js --frontend → 110 pass（无回归）。首次正文 DOM 实测未覆盖。

## 6. 目标达成情况与未验证项

| 目标 | 结果 |
| --- | --- |
| 热态本地检索 P50≤1s / P95≤2s | 合成隔离基准 509ms/516ms，达到；生产启用后的真实值未测，不承诺 |
| 查询向量缓存命中不调用外部 API | 隔离 mock 验证达到（0 次外部 MockTransport 调用）；生产未启用 |
| 课程问答首正文 5~12s、完整 20~35s | **未验证**：未获授权真实模型/Embedding 配对测试；本次不改模型/输出预算/Prompt，真实端到端变化需启用后测量 |
| 小涯生成期间展示安全正文 | mock 逐帧 unit/SSE 集成证明首 content 可在完成前到达；真实浏览器 DOM 未测 |
| 不降低检索准确性与功能完整性 | frozen 结果 ID/分数完全一致；flags off 原路径保留；新增/既有回归见 REGRESSION_REPORT；严格审核未改 |
| 冷启动、新问题、重复问题、缓存命中/未命中、并发 | 已测：冷态 2640ms、热态 509ms（snapshot）；查询缓存命中/未命中 mock 次数；并行 delay；未完成：N=1/2/4 全链路吞吐/lag、真实 embedding 命中与未命中毫秒、Memory RSS（仅估算 cache 192MB 上限与 16.97MB accounted vectors，未测 RSS） |

## 7. 结论

在隔离合成语料、固定 mock embedding 下，快照+并行+请求内复用把热态本地检索 P50 从 2427ms 降到 509ms（-79%）、DB 调用从 1235 次降到 4 次，冻结检索结果完全相同；冷态首次因快照构建略升 5%。这些证明了重复装载/解析/归一化和候选重读已被消除。它**不是**真实 embedding/模型端到端时间；真实 4~9s/22~31s 的外部等待未被 mock 替代，且生产未启用。后续应按 ROLLBACK.md 经用户批准分步开启并用真实只读/授权配对测量验证端到端。
