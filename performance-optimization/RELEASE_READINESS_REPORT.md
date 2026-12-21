# 上线前最终验证与发布就绪报告（performance-optimization/RELEASE_READINESS_REPORT.md）

日期：2026-12-20；依据 FINAL_ACCEPTANCE_REPORT.md 与用户本轮要求。未重启生产、未改生产配置/数据库、未安装依赖、未替换算法、未调用真实付费 API、未 commit/push/deploy。

## 1. 正式上线建议摘要

- **可上线的功能（待批准维护窗口启用）**：课程资料快照缓存、检索并行化、查询 Embedding 缓存、Embedding HTTP 连接复用四项；证据 fastpath 保持关闭；文本预留槽位保持 0。
- 可开启开关：XUEYA_RETRIEVAL_SNAPSHOT_CACHE=1、XUEYA_RETRIEVAL_PARALLEL=1、XUEYA_EMBEDDING_QUERY_CACHE=1（TTL=600、MAX_ENTRIES=128）、XUEYA_EMBEDDING_CONNECTION_REUSE=1；XUEYA_EVIDENCE_VERSION_FASTPATH=0、XUEYA_TEXT_RESERVED_SLOTS=0。
- 主助手/小涯真实浏览器核心链路（首字、流式、引用清洗、异常回退、旧 JSON、桌面+移动端）**通过**；取消的 UI 停止通过，但 mock provider 未观察到底层取消（provider_cancelled=0）→ 取消底层资源释放**未完全通过，待修**；课程切换浏览器操作**未完成/未通过**（未找到课程切换按钮对应 DOM），需补 UI 选择器验收。整体浏览器验收 ok=false，未宣称全部通过。
- 生产当前只读状态：PID 44796，health ok=true, engine=deepseek, model=deepseek-v4.1-flash, instanceId 3bc48a40-d431-4b2f-ac82-9443492ff3f0；RSS 45MB / private 94MB；主机总内存 32397MB、空闲 13894MB。启用后首快照预计额外约 323MB RSS（见第 5 节），余量足够；建议快照容量保持默认 1 条/128MB。

## 2. 本轮修复的隔离浏览器环境（任务 2）

原问题根因：隔离应用启用了 LocalAccount；未注册账号时 AccountStatus configured=false/authenticated=true，前端 account.js gate 进入登录等待而阻塞 app.js 初始化；同时新账号 owner 为 account-<sha256(username)[:40]>，种子资料在 local-user 下不可见。

修复（仅验收脚本 performance-optimization/acceptance/browser_acceptance.py，不改产品源码）：
- 服务器启动后调用 /api/platform/bootstrap 取 token，POST /api/account/setup 创建真实本地账号并取得 xueya_session cookie；
- 将临时 DB 的 entities/courses/workspaces 归属迁移到 account owner；增加第二门课程 course-2 副本用于课程切换；
- Playwright 浏览器上下文注入 xueya_session cookie，使用真实前端账号初始化；
- 对遮挡的 companion open/发送/停止按钮用 DOM el.click() 触发真实 click 事件（绕过 fixed 桌宠层 pointer 拦截；真实界面按钮可正常展示）；
- hash 导航 #space/ask；Playwright 使用工作区本地 TEMP 规避系统 temp EPERM。

结果证据：evidence/browser-acceptance.json、browser-acceptance.log。

## 3. 真实 Playwright 浏览器验收结果（任务 2/7）

环境：Chromium headless；隔离 uvicorn + 临时 db + mock provider；Desktop 1280×900、Mobile 390×844；真实前端 app.js/XueyaChat/XueyaSSE/companion SSE。

| 检查 | 实测结果 | 判定 |
| --- | --- | --- |
| 登录/UI 初始化 | platform.available=true, account=perfuser, readyState=complete | 通过 |
| 主助手流式首字在完整生成前 | first visible elapsed=1147.7ms；当时 fake.finished_at=null（mock 首 chunk 后 sleep 1.2s）；文本“根据课程资料，冒泡排序”出现；“正在输出…已显示 11 字” | 通过（真实浏览器，mock 1.2s 非真实模型） |
| 主助手完成/引用清洗 | done≈2.0s；回答含引用 chip=1；非法 [9] 未泄漏；provider calls=1（无重复生成）；来源 1 条 | 通过 |
| 小涯增量流式首字 | first visible elapsed=134.0ms；在 fake 完成前（sleep 1.2s）；显示“小涯 · 回答核对中”，正文已逐步出现 | 通过 |
| 小涯完成/引用清洗 | 完成文本不含 [9]；calls=1；无重复答案 | 通过 |
| 主助手异常回退 | mock provider 抛错 → UI“回答未完成…没有自动重试”；无页面错误 | 通过 |
| 旧 JSON 兼容 | POST /api/learning/space/companion/chat status=200 ok=true，reply answer 长度27 | 通过 |
| 桌面/移动端布局 | 移动端 #chatInput 可见、小涯输入可见；两者 pageerror=[] | 通过（基础可见性，未做像素对照） |
| 取消 | 点击停止生成后 UI 显示“已停止生成。你可以修改问题或重新发送。”，但等待2.5s后 mock provider 的取消计数=0（Fake.stream 的 finally 未执行）→ 客户端中止有效，底层流取消/资源释放未证实 | **部分通过，底层未通过** |
| 课程切换 | 点击 [data-manage-courses] 后等待 [data-select-course="course-2"] 超时；#courseSelect 不存在；原因推测管理课程弹窗渲染/选择器或切换 UI 入口与当前版本差异 | **未通过/未完成**；course-2 已存在后端与工作区但真实 UI 切换未验证 |
| 定位/覆盖 | 页面 errors=[]；未做正式生产浏览器/真实模型浏览器测试（生产未启用） | 限制 |

结论：主助手与小涯“首字在完成前可见、增量流式、引用清洗、异常回退、旧 JSON、移动端基础布局”在真实浏览器+模拟 provider 下通过；取消底层和课程切换未通过，整体浏览器验收尚未全绿，不满足“所有项通过”的上线门槛；需修复后复测。

## 4. 四项优化配置与启用前确认（任务 3）

- 启用清单：snapshot cache / parallel retrieval / embedding query cache / embedding connection reuse；四项主优化完整 flags-on 回归 1358 passed / 7 skipped（前轮 evidence/full-pytest-flags-on.log），前端 110 passed。
- 保持 0：evidence fastpath（实测 guard 68.14ms vs full 1.03ms 更慢；且权限 meta 变更不改变 token，未证明安全）；text_reserved_slots（仅独立定向 58 + 组合 15，未完成完整并发/饥饿验收，按需求生产保持0）。
- 内存余量实测：仅读生产 PID 44796 WorkingSet 45MB、Private 94MB；主机总 32397MB、空闲 13894MB。单快照 RSS 增量 +322.94MB（104.68→427.62MB），两课程同时（手动 8/256MB）RSS 748.98MB（+644.30MB）；LRU 淘汰后 499.75MB（分配器保留）。默认 1 条/128MB 时预计生产稳定 RSS≈45+323≈368MB（加上其他用户/历史数据可能更高，需启用后观测）；13.9GB 空闲充足。**必须保持 max_entries=1、max_snapshot_bytes=128MB，勿开多课程常驻**。
- 回退：关闭对应 XUEYA_* 并重启；快照/查询缓存均进程内可丢弃，无 schema/数据迁移；生产启用需维护窗口和重新登录。详见 ROLLBACK.md。

## 5. 内存统计与 NumPy 可行性评估（任务 4）

- 已修复 Python list 统计：单快照 accounted 69.4MB（其中向量 68.04MB、sources 1.33MB），tracemalloc current 66.23MB；旧统计 16.97MB 为 undercount；但实际 RSS 增量 323MB 包含解析临时峰值/分配器驻留，容量统计≠进程 RSS，已如实报告。
- NumPy 评估（不改代码/未安装依赖）：独立 C:\Users\12638\anaconda3\python.exe 自带 numpy 2.3.5；.**venv 无 numpy**（引入需加依赖/部署变更，未做）。合成 518×4096 归一化向量实验（evidence/numpy-eval.log）：
  - Python list exact：212.97ms；float64 构建 85.11ms、矩阵乘向量 4.77ms；float32 构建 92.79ms、矩阵乘 2.81ms；
  - 连续内存 float64 16.97MB、float32 8.49MB（对比 Python list 向量对象约 68MB；可释放约 4×/8×）。
  - 等价性：本随机样本 float64 与 float32 排序均与 list 一致；max abs diff f64 6.59e-17、f32 2.34e-8。float32 在临界分数/阈值 .25/并列 source_order 附近存在改变排序风险，必须做浮点边界/并列回归；float64 更稳但需验证与旧 sum 顺序的 tie。
  - 事件循环：NumPy 构建 85ms、matvec 4.77ms 仍是同步 CPU，需在现有有界 executor 执行或保持快照预构建；不能只换成 numpy 仍同步跑在 loop 上。峰值构建需从 SQLite/JSON 直接写连续 buffer，避免 Python list→numpy 双份；当前匿名代码未实现/未测峰值 RSS。
  - 结论：可行但**本轮不切换**；未来需用户批准加入 NumPy 依赖、实现 float64 连续矩阵 + 穷举等价/并发/RSS 验收；float32 暂不推荐。暂不改变现有 Python list 快照实现，避免引入未证实复杂度。

## 6. 真实 API 配对测试方案（任务 5，未执行）

- 上限：**5 组配对 = 最多 10 次文本模型请求 + 最多 10 次查询 Embedding 请求**；不调用 OCR、Rerank、联网搜索；不自动重试；每请求前检查硬计数器，达到上限立即停止；不修改生产 .env/数据库，使用隔离环境与测试账号/临时 DB。
- 设计：配对 A（优化 off，冷技能） vs B（优化开，暖查询缓存）各 5 组：3 个非敏感问题（冒泡排序、最小生成树、C++ 追问），重复问题用于观察缓存命中；cold=新进程/无快照无查询缓存（前 1 次），warm=同进程重复；如预算紧可缩减为 5 配对（10+10 即上限）。每组记录：本地检索（sources/lexical/vector/exact/compress）、Embedding（connect/TTFB/total，是否 cache hit）、模型 TTFT、完整生成、浏览器首次可见正文与完整响应时间、cache hit/miss、RSS、event-loop lag；每调用记录 request_id、usage tokens、费用估算/计费状态；设置 stop 条件（超时、错误、预算）。
- 费用：本轮未发起，**实际调用数=0，费用=0**；执行时按供应商实际 usage/账单记录（OpenCode Go 文本、Moark 8B embedding），不虚报金额；预算金额需用户授权时确认（可按单次价格×10 文本+10 embedding 预留硬上限，价格以账单为准）。
- 通过标准：同请求结果来源/引用等价；缓存命中外部调用=0；记录可解释的检索/Embedding/模型/前端时间；若真实端点差异导致未达 5~12s 首正文，报告实测不承诺。

## 7. 待验证事项与上线决策

必须修复/验证后才全量上线：取消时服务端流与 provider 资源真实释放（当前 fake cancel=0）；课程切换真实 UI 验收；浏览器正式/真实模型链路（本轮仅 mock）；真实 API 配对与费用；证据版本 fastpath（保持关闭，不实施新 revision 本轮）；文本预留槽位（保持 0）。
可先作为试运行启用：四项优化配置（默认容量 1/128MB）；启用后先观察 RSS/错误率/首字与回退；不能把 mock 基准收益当真实 API 收益。

## 8. 本轮修改/新增文件与约束

- 新增/修复：performance-optimization/acceptance/browser_acceptance.py（真实 Playwright 验收、账号/owner 修复、取消/切换探测）、acceptance/browser_diag.py、bench/numpy_eval.py、evidence/{browser-acceptance.json,browser-acceptance.log,numpy-eval.log,browser-diag.log}、RELEASE_READINESS_REPORT.md。未修改产品源码、未引入新依赖、未切换算法、未启用证据 fastpath/预留槽位、未改生产配置/数据、未重启生产、未 commit/push/deploy。
- 结论：**主助手与小涯核心流式与引用安全在真实浏览器通过；取消底层、课程切换、正式环境真实 API 仍未通过/未验证；四项优化可准备试运行，等待用户批准维护窗口启用与真实配对预算。**
