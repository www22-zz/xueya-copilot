# 学涯 Copilot 流式输出与滚动交互修复报告

日期：2026-12-21  
范围：基于 `docs/qa-auto-rag/STREAM_SCROLL_DIAGNOSIS.md` 的针对性修复；保留工作区全部既有修改；未修改生产数据库、正式配置或重启正式服务；未 commit / push / 发布。

## 0. 结论摘要

| 目标 | 结果 |
|---|---|
| 消除主助手“慢速 reveal + 结束后全文 typewriter 重播” | **已完成**。主助手链路不再使用 `streamReveal` / `typewriter`；`ai.text` 是唯一权威正文；每帧最多一次 DOM 合并更新；`done` 只做一次权威校准，不清空重播。 |
| 恢复真正的即时流式显示（未被账号级保护的路径） | **已完成**。mock 浏览器中正文随上游 chunk 多次单调更新，无人工限速、无等待动画；非受保护账号的原生 SSE 增量路径保持原样。 |
| 主助手 / 小涯顶部锚定与滚动控制 | **已完成**。统一 `XueyaChatScroll` 控制器：新回答起点自动锚定到容器顶部附近后停止跟底；用户滚轮/触摸/键盘/滚动条/滚动立即接管；完成、取消、异常、引用、推荐问题异步重渲染均保持阅读位置。 |
| 受保护账号真实流式输出 | **按安全约束保留全局缓冲**。现有产品策略要求账号范围内存在受保护来源时所有 SSE 正文完成前不发布；无法证明缩小范围与全局检查等价，故未放宽。受保护路径在完成时一次性展示完整答案，不再模拟打字或重播。详见 §6。 |
| 真实 API 验收 | 完成 2 个目标问题（其中资料问答首次遇到上游连接中断，隔离重试一次成功）；无前端额外数秒播放延迟、无非预期重复播放。 |
| 测试 | 前端 71 passed；后端定向回归 65 passed；mock 浏览器验收 pass；JS 静态平衡与 diff 检查 pass。 |

---

## 1. 实际修改内容与代码位置

### 1.1 前端主助手：即时更新与去重播

**`frontend/js/app.js`**

- 移除 `askNow()` 中 `streamReveal` 创建、`reveal.setTarget`、`await streamReveal.drain()`，以及结束后的 `typewriter.start()` 全文重播；主助手不再等待任何动画计时器。
- 移除旧的 `userScrolledUp` / `isProgrammaticScroll` / `scrollRafId` / `paintAi` 内 `scrollTop=scrollHeight` 与 `window.scrollBy`。
- 新增每请求 `requestPaint()`（`:342`）：`onUpdate` 先同步写入 `ai` 消息状态，再用 `requestAnimationFrame` 合并短时间 DOM 更新；不延迟文本状态。
- `paintAi()`（`:354`）按稳定消息 ID 查找 DOM：
  ```js
  const article=$$('#chatThread .ai-message').find(el=>el.dataset.messageId===String(ai.id));
  ```
  不再使用 `.at(-1)` 猜测当前消息。
- `.rich-content` 采用增量/前缀追加与替换兜底；稳定保留消息节点与正文容器，避免每帧无谓重建整条消息。
- `onUpdate`（`:408`）统一委托 `applyStreamUpdate(ai, update)`，不再区分 reveal/draft 双路径。
- `done` / 返回结果阶段只合并元数据与一次权威文本校准（`:462-468`）：
  ```js
  ai.draft=false;ai.organizing=false;
  if(typeof finalAnswer==='string'&&finalAnswer!==ai.text)ai.text=finalAnswer;
  ```
  不再 `ai.text=''` 后重播。
- `workflow.resetAnswer` 仍由 `chat-service` 立即清空累积值与 `ai.text`；保留工具调用前丢弃临时草稿的语义。
- `finally` 中最终 `render()` 保留引用/状态/推荐问题展示；`render()` 通过滚动控制器恢复锚点，不再 `scrollTop=scrollHeight`。
- 主助手接入共享 `XueyaChatScroll`（`:66-81`），`syncScrollButton()` 管理“↓ 回到最新”按钮；按钮点击才滚动到底部，且不抢焦点。

**`frontend/js/services/chat-service.js`**

- `applyStreamUpdate`（`:409-427`）：
  - `final:true` 且带字符串 `answer` 时**立即写入** `message.text`，不再以 `streamed===true` 为前提；
  - `draft:true` 仍禁止写入正文，只更新 `draft` / `organizing` / `progress` / `reasoning`；
  - 保留 SSE 累计逻辑、单次 reader、断流 partial、取消、引用修正与 `workflow.resetAnswer`。
- 保留 `createTypewriter` / `createStreamReveal` 导出及工具函数（满足兼容与其他测试），但主助手生产链路已无调用。

### 1.2 消息稳定 ID 与视图

**`frontend/js/ui/workspace-views.js`、`frontend/js/ui/views.js`**
- 用户与 AI 消息 `<article>` 均增加 `data-message-id="${e(m.id||index)}"`。
- 备用 `views.js` 的 `#chatThread` 补充 `data-session-id="${e(state.sessionId)}"`。

### 1.3 小涯：原位流式更新与滚动

**`frontend/js/study-companion.js`**
- 消息在加载/发送时分配并持久化稳定 `id`；文章带 `data-message-id`。
- `drawMessages()`（`:97`）只在消息集合变化/完成时重建，并在重建前后调用滚动控制器 `beforeRender` / `afterRender` 保存恢复阅读锚点。
- 新增 `paintStreamingAnswer()`（`:105`）：流式期间只更新当前回答文章内部 `[data-companion-answer]`，保持文章节点稳定，不重绘全部历史。
- 移除 `if (nearBottom || busy) list.scrollTop = list.scrollHeight`，改为顶部锚定控制器；发送后用 `scroll.startAnswer(answer.id, course)` 锚定回答起点。
- `onUpdate` 忽略 `draft:true`；取消/异常/完成在 `finally` 中先完成最终绘制/校准，再 `finishAnswer`，不会因 `busy` 强制滚到底。
- 源按钮/链接改为容器级事件委托，避免每次重绘重绑；新增“↓ 回到最新”按钮 `[data-companion-scroll-bottom]`；补齐 `partial` 状态展示。

### 1.4 统一滚动控制器

**新增 `frontend/js/ui/chat-scroll.js`**（在 `frontend/index.html:150` 于 `study-companion.js` / `app.js` 前加载）

状态机：`anchoring`（短回答/起点未到顶时仅跟到起点可固定）→ `anchored`（回答起点到达 `topOffset` 后停止跟底）→ `free`（用户接管或完成后保持）→ `follow`（仅用户显式点击“回到最新”时跟随尾部直到用户再次滚动）。

能力与关键细节：

- **顶部锚定**：`startAnswer(id)` 记录当前回答文章；按 `contentTop(el)-topOffset` 计算位置；长回答直接锚定；短回答在内容尚不足以把起点顶到顶部时仅跟到 `maxScroll`，一旦起点可到达顶部即锁定并停止跟随尾部。
- **用户意图接管**：监听 `wheel` / `touchstart`+`touchmove` / `keydown`（PageUp/PageDown/Arrow/Home/End/Space）/ 容器 `pointerdown`/`mousedown`（滚动条拖动）/ 非程序性 `scroll`；任何用户意图立即 `mode='free'`、取消待执行定位、清空程序性写入记录。
- **修复程序性滚动吞事件**：不再使用残留布尔标记。记录写入后浏览器实际 clamp 的 `scrollTop` 值；写入后 350ms 内若浏览器因布局 clamp 到当前最大值也视为程序性滚动；其余滚动事件交给用户。测试中已覆盖“程序性写入实际被 clamp（854→806）”的真实浏览器场景。
- **跨渲染锚点**：`beforeRender()` 捕获首个可见消息 `{messageId, offset}` 与滚动位置；`afterRender()` 同会话按 `contentTop(id)-offset` 恢复，消息缺失则回退旧 `scrollTop`；会话切换保存每会话位置并重置当前 turn 状态；首次加载/新会话默认底部一次。
- **重渲染稳定**：异步推荐问题/引用/完成 `render()` 走同一锚点恢复；控制器自身不发 `window.scrollBy`，不移动外层页面。
- **可访问/移动端**：小涯消息区 `tabindex="0"` 支持键盘；滚动容器设置 `scroll-behavior:auto; overflow-anchor:none`（`workspace.css:49`、`study-companion.css:42-43`）；`ResizeObserver` 监听容器尺寸变化并在锚定/跟随阶段校正；小涯按钮绝对定位不参与滚动内容高度。

### 1.5 后端安全与 SSE 契约

**`backend/xueya/account_scope.py:80-81`**
- 唯一后端代码改动：受保护账号的全局缓冲丢弃类型由 `('content','reasoning')` 扩展为 `('content','reasoning','draft')`，防止未核验草稿正文成为潜在绕过分片过滤的通道；未放宽任何保护。
- 其余 `account_scope.py` / `rag_scope_adapter.py` / `app.py` / `agent.py` / `companion_stream.py` 未修改；全局缓冲策略与 `done` 合成逻辑保持原样。

**SSE 契约核对**
- 主助手：`/api/agent/stream` 流式内容为带 `format:'markdown'` 的 JSON 包装 `content` 增量；`done.answer` 为完整正文；保护账号下中间件丢弃 prose，在 `done` 前发布单条兼容 `content`（`{"answer", "sources"}`，无 `format`）+ `done`。
- 小涯：`/api/learning/space/companion/stream` 普通流为纯文本 `content` 增量 + `done.reply`；保护账号下 `content` 被丢弃，由 `done.reply` 提供最终答案（不合成额外 content，不改变既有契约）。
- 前端现在同时兼容：多条 content、单条 content、仅 done、JSON 非流式、断流 partial、取消、`resetAnswer`、引用修正；`done` 只做校准，不清空重播。

### 1.6 测试文件

- 新增 `tests/unit/chat-scroll.test.js`（7 个控制器状态/锚点/用户意图/会话/按钮测试）。
- 更新 `tests/unit/chat-ux.test.js`、`tests/unit/qa-frontend.test.js`（最终正文立即提交、单 content 无重播、引用修正直接替换、`resetAnswer` 清空、稳定消息 ID）。
- 新增 `tests/python/test_stream_protection_contract.py`（受保护账号单条合成 content + 完整 `done.answer`、受保护历史、auto-RAG 工具两轮、含跨分片受保护原文与 `draft` 丢弃）。
- 保留 `tests/unit/stream-reveal.test.js` 通过，证明旧工具函数仍可导出使用且未误删。

---

## 2. 修复前后时间对比

### 2.1 Mock 浏览器对比（同一文本长度量级）

| 场景 | 修复前（诊断报告） | 修复后（本次 mock 浏览器） |
|---|---|---|
| 普通直答（无保护） | 上游 10 chunks t=241..1359ms；前端首字 316ms，慢速 reveal 到 1458 字 t=9554ms（首字→最终约 9.2s） | 上游 chunk 到达后按 rAF 合并显示：t=709ms len510 → 5 个单调递增点 → t=831ms len871；`maxDrop=0`；无额外等待（显示跨度约 122ms） |
| 普通直答（受保护账号，全局缓冲） | 单条 content+done t=1349ms；首屏 1431ms；慢速显示至 1457 字 t=10602ms；**清空到 39 字**；1.69s 重播到 1458 字 t=12292ms | 单条 content+done 到达后一次显示：t=506ms len25（**仅一次正向长度变化**）；`maxDrop=0`；无清空/重播；总耗时 507.7ms |
| 资料问答（受保护，含 RAG） | 首屏 1579ms；慢速显示至 1440 字 t=10576ms；**降到 38 字** t=10638ms；1.68s 重播到 1443 字 t=12320ms | 同受保护单次展示逻辑；真实 RAG 调用次数不变；无前端清空/重播（见 §3 真实记录） |

### 2.2 真实 API 对比（隔离环境，2 条目标问题）

> 说明：修复前后上游 API 延迟不同，绝对总耗时不直接对比；关键指标是**首个可见正文到最终完成的额外播放跨度**与**是否出现长度回退/重播**。

| 问题 | 修复前（STREAM_SCROLL_DIAGNOSIS） | 修复后（本次隔离真实验收） |
|---|---|---|
| 1. 什么是冒泡排序？ | 上游正文首字 t=9402.5ms（单条 content）；前端首字 9475ms；慢显到 1145 字 t=17877ms；**降到 33 字**；1.72s 重播到 1148 字 t=19652ms；首字→最终 **10.18s** | 上游首个正文 chunk 11.50s（172 个上游 content 事件 11.50→17.61s）；下游首个 content+done 17.8897s；浏览器首个可见正文 18.175s；最终 18.175s；**可见跨度 0ms，maxDrop=0**；模型 1 / RAG 0 / Embedding 0；服务端 `totalMs=11.33s` |
| 2. 根据课程资料解释冒泡排序。 | 上游 content+done t=25731ms；前端首字 25789ms；慢显到 1241 字 t=34648ms；**降到 31 字**；1.7s 重播到 1243 字 t=36390ms；首字→最终 **10.60s** | 隔离重试成功：请求开始于浏览器点击后 5.42s；上游首正文 26.12s；上游末正文 76.61s（248 个 content 事件，第二轮）；下游首个 content 77.1405s；done 77.1406s；浏览器首可见 77.498s；**可见跨度 0ms，maxDrop=0**；模型 2 / RAG 1 / Embedding 1 / 查询缓存命中 0；来源 1；服务端 UI 标注总耗时 71.3s |

补充：
- 首次资料问答尝试遇到**上游连接中断**：上游 171 个 content 事件持续到 97.1s 后连接关闭，未收到 `done`；下游无 content/done；前端只显示一次错误提示（`timeline=[len0, len28]`，无回退重播）。这是外部 API 连接问题，不是重复生成或前端重播缺陷；随后隔离重试成功。
- 真实点击到可见时间在两条请求中还包含请求发起前的 `workspace.syncDocuments()`（本次实测约 5.4s）；这是既有初始化同步耗时，不属于本次流式/滚动改动，未在本轮扩大修改范围。
- 修复后两条真实请求的下游保护路径均为单条完整 content + done，浏览器只在完成时显示一次；没有旧版的“慢速 reveal → 清空 → typewriter 重播”，也没有额外等待动画结束的延迟。

---

## 3. SSE 事件与前端显示时间线

### 3.1 Mock：无保护账号（真实流式）

- 后端路径：`/api/agent/stream`，`qa_auto_rag=False`，`augmented` 路径，无受保护 source。
- SSE：多条 `content`（`format:'markdown'` JSON 包装增量）→ `workflow` validate → `done`。
- 浏览器时间线（相对发送）：
  - `{t:0,len:0}`（新消息占位）
  - 多个递增更新点：`{t:709,len:510}` → … → `{t:831,len:871}`
  - 结束/最终 `render()` 后无长度回退，`maxDrop=0`。
- 旧 `streamReveal` 由 64–190 cps 人为限速；现为上游到达即更新状态、每帧最多一次 DOM 写入。

### 3.2 Mock：受保护账号（单条完整 content + done）

- SSE 输出：`workflow`（generate/…）→ 单条合成 `content`（JSON `{"answer","sources"}`，无 `format`）→ `done(answer)`。
- 浏览器时间线：`{t:133,len:0}` → `{t:506,len:25}`（仅一次）；`maxDrop=0`；总耗时 507.7ms。
- 无 `streamReveal` 慢速播放、无清空、无 `typewriter` 重播。

### 3.3 真实请求 1：`什么是冒泡排序？`

- 事件（相对浏览器点击）：首个 workflow 下游帧 9.649s；上游首个 content 11.501s；上游末 content 17.607s；下游 content 17.8897s；下游 done 17.8898s。
- 浏览器：首个可见正文 18.175s；最终可见 18.175s；`maxDrop=0`。
- 调用次数（`done.timings`）：`modelCalls=1, ragCalls=0, embeddingCalls=0, queryCacheHits=0`；`engine=general-chat`；`sources=0`。
- 事件序列：`workflow`（generate…）→ `content`（单条合成）→ `done`。

### 3.4 真实请求 2：`根据课程资料解释冒泡排序。`

- 第一次尝试：5 个 workflow 后上游连接中断；无下游 content/done；前端错误文本仅显示一次（`timeline=[len0,len28]`）。
- 重试成功：
  - 事件（相对浏览器点击）：请求开始 5.42s；首个 workflow 下游帧 8.956s；首个上游 content 26.124s；上游末 content 76.613s；下游首个 content 77.1405s；下游 done 77.1406s。
  - 浏览器：首个可见正文 77.498s；最终可见 77.498s；`maxDrop=0`。
  - 调用次数：`modelCalls=2, ragCalls=1, embeddingCalls=1, queryCacheHits=0`；`engine=augmented-rag`；`sources=1`；`answerLen=1571`。
  - 事件序列：`workflow` × 6（generate/tool/retrieve/retrieve/generate/validate）→ `content`（单条合成）→ `done`。
  - 第二轮模型生成是 auto-RAG 设计内流程；没有第三次模型生成或前端重播。

---

## 4. 滚动交互验收结果

Mock 浏览器（独立临时数据库 + 本地 mock provider，零付费调用）：

| 场景 | 观测结果 |
|---|---|
| 长回答顶部锚定 | 第二次回答发送后：`scrollTop=1114`，回答顶部相对 `#chatThread` 顶部 `top=12.375px`；继续流式更新 700ms 后仍为 `scrollTop=1114, top=12.375px`；`maxScroll=1445`，未跟到底部 |
| 完成 + 异步推荐问题返回 | 推荐问题渲染后 `scrollTop=1114, top=12.375px`，`hasSuggestions=true`；没有强制回底 |
| 用户滚轮接管 | 第三问流式中用真实 `mouse.wheel(0,-420)` 后 `scrollTop=1389`；后续 chunk 完成仍保持 `1389`；“回到最新”按钮出现；点击后跳到底部 `2393/2393`，按钮隐藏；后续不抢占 |
| 外层页面 | 所有主助手滚动测试 `window.scrollY=0`；`paintAi` 中已无 `window.scrollBy` |
| 取消 | 慢回答流式中上滚至 `scrollTop=2499`，点击停止后 provider 观察 `cancelled=1`；文本变为“已停止生成。你可以修改问题或重新发送。”；旧草稿文本被清除；停止后 `scrollTop=2499` 保持不变 |
| 短回答 | 控制器单元测试覆盖：容器无法滚动时 `seek` 只到 `maxScroll`；内容足够将起点顶到顶部后锁在 `topOffset`，后续增长不再移动 |
| 小涯顶部锚定/节点稳定 | 回答开始时 `top=8px, scrollTop=86`；流式期间文章 DOM 节点对比 `nodeStable=true`，长度 352→692；完成后 `top=8px, scrollTop=86`，长度 882；无强制跟底 |
| 小涯用户滚动/键盘/触摸/滚动条拖动 | 控制器单元测试覆盖 `wheel`、`touchmove`（阈值>4px）、`keydown`（PageUp/PageDown/Arrow/Home/End/Space）、容器 `pointerdown/mousedown` 与非程序性 `scroll`；均立即 `free` 并取消自动定位 |
| 会话切换/新消息独立性 | 控制器按 `sessionId` 保存位置；切换会话重置 active turn/mode 并恢复目标会话位置/默认底部；新发送重新 `startAnswer` 独立锚定 |
| 程序性滚动 clamp 处理 | 真实浏览器复现：写入 854 被浏览器 clamp 到 806 并触发 scroll 事件；控制器识别为自身写入，不再误判为用户滚动（修复前会误释放跟随） |
| 无动画等待 | 主助手不再调用 `streamReveal.drain` / `typewriter.start`；取消/失败/完成不等待计时器 |

真实请求中：
- Q1/Q2 完成时浏览器只发生一次正文长度变化（`maxDrop=0`），无滚动重播导致的跳变；外层 `window.scrollY` 未由聊天代码调用改变（真实脚本未记录非零 `window.scrollY`）。

---

## 5. 安全保护验证结果

### 5.1 保留全局缓冲的原因与等价性结论

结论：**保留现有账号级、输出侧全局原文保护，不将 `has_protected_sources` 改为按请求/生成阶段放行。**

依据：

1. 当前文档契约明确规定：存在受保护来源时正文在最终核验后发布；中间件对受保护账号丢弃所有中间正文，仅在 `done` 前以已投影的完整答案合成兼容 content，确保跨 SSE 分片的受保护 quote 不会泄露（`docs/api-contracts.md:94`、`docs/delivery/FINAL-DELIVERY.md:482`）。
2. `public_api_projector` 的扫描范围包含当前账号与平台预置范围（`local-user`）的所有受保护文档/来源；生产任意账号因平台预置栈与队列资料均处于该保护范围。
3. 以下泄露路径无法仅凭 `sources=[]`、请求分类、当前检索结果或 `done.sources` 证明安全：
   - 跨 SSE content 分片的受保护原文（逐帧 `project` 无法拼出完整 quote；JSON 包装下换行/引号还会变成 `\n`/`\"`）；
   - 历史消息、问题文本中的完整/片段原文；
   - 截断到 1200/1500 字的检索 prompt/工具结果（不一定等于完整 quote 字符串）；
   - auto-RAG 第一轮先输出正文、之后工具调用发现受保护来源，或第二轮工具结果混合公开/受保护来源；
   - 严格核验路径、planner/tool 多轮结果、reasoning、draft 路径；
   - 模型先验/客户端拼接片段导致的非上下文原文输出；
   - 动态保护状态变化（长流期间来源被标记/修订）。
4. 仅靠上下文污点门控而保留逐帧 `project` 仍不等价（跨分片/转义/先验输出）；要做到请求级实时流式，必须新增**提供者边界粘性污点追踪 + 跨分片流式输出检测/回退（含 JSON 解码与前缀 holdback）**，并经过完整安全评审与大量边界测试。本轮在“不削弱安全策略”的约束下不进行此类高风险改造。

### 5.2 已验证的安全边界

新增 `tests/python/test_stream_protection_contract.py`（全部通过）：

- 受保护账号普通问题即使 `sources=[]` 仍全局缓冲：上游将受保护 quote 拆成多个 delta，SSE 中无任何原文前缀；仅一条合成 content（无 `format`）+ `done.answer`，`done.answer` 中原文替换为 `[平台资料正文受保护]`。
- 历史消息含完整受保护 quote 时仍缓冲，不会因当前无检索来源而放行。
- auto-RAG 第一轮草稿 + 工具调用 + 第二轮受保护引用：两轮中间 content 都不下发，最终只出现一条合成 content 与 done；模型调用保持设计内 2 次。
- 中间件补充丢弃 `draft` 帧：构造跨分片受保护原文的 draft 事件不会出现在响应中，只保留合成 content + done。

既有 `test_private_library_boundary.py`（跨分片受保护 SSE 测试）、`test_rag_boundary_and_blackbox.py`、`test_qa_auto_rag.py`、`test_qa_auto_rag_companion.py` 全部通过（合计 65 passed）。

前端修复未触碰任何脱敏/投影逻辑；受保护路径依然是“完成时一次展示”，仅移除了动画重播和等待。

### 5.3 可选后续方案（需产品/安全确认）

1. **保持现状（推荐本轮）**：全局缓冲 + 前端完成时一次展示；安全等价性最强。
2. **请求级/阶段级安全流式（后续独立项目）**：在 provider 边界对所有 model 输入（系统提示、历史、当前资料、工具结果、截断片段）做粘性污点判定；同时在编码 SSE JSON 之前对模型原始输出做跨分片多模式流式脱敏（前缀/后缀 holdback，覆盖换行/转义），并对 `done` 全文再投影校准；需补齐混合来源、截断片段、动态变更、并发隔离等安全测试，不能仅按 `sources=[]` / 问题类型 / 模型自述放行。
3. **放宽为“上下文无污点即可流式”**：不推荐，无法证明与当前全局输出检查等价。

---

## 6. 测试与验收汇总

| 项目 | 结果 |
|---|---|
| 前端 Node 单测（`chat-ux`、`qa-frontend`、`streaming`、`draft-streaming`、`stream-reveal`、`chat-scroll`、`qa-auto-rag`） | **71 passed / 0 failed** |
| 后端 Python 定向回归（`test_stream_protection_contract`、`test_private_library_boundary`、`test_rag_boundary_and_blackbox`、`test_qa_auto_rag`、`test_qa_auto_rag_companion`） | **65 passed / 0 failed** |
| Mock Playwright（真实前端 + 本地 mock provider，隔离数据；双场景：无保护流式/锚定/用户滚轮/推荐问题/取消/小涯，受保护单次展示） | **通过**；无页面错误 |
| 真实 API 隔离验收（目标两问；使用隔离数据副本；未触生产） | Q1 成功；Q2 首次上游连接中断，**隔离重试一次成功**；无前端额外播放/重播；调用次数符合设计（Q1 1/0/0，Q2 2/1/1） |
| JS 平衡检查 `scripts/check_js_balance.py` | `BALANCE OK for all files` |
| `git diff --check`（本次修改文件） | 无输出（通过） |
| 生产数据库/正式配置/服务 | **未触碰、未重启** |
| Git | 未 commit / push / 发布 |

---

## 7. 未解决问题、剩余风险与回滚方法

### 7.1 未解决问题 / 剩余风险

1. **受保护账号仍没有原生 token 级流式**：这是当前安全策略的明确取舍。生产账号存在平台受保护资料，因此普通直答也在完成时一次显示；前端已消除所有人为慢播和二次重播，但不会出现逐字/逐块增长。若必须恢复真实流式，需要按 §5.3 方案完成独立安全设计与评审。
2. **真实上游延迟与连接中断**：本次 Q1 服务端回答耗时约 11.3s（上游首正文 11.5s 相对点击），Q2 成功那次标注 71.3s，且首次尝试在约 97s 上游连接中断；属于外部 API 波动/连接问题，应用按设计安全失败、无自动无限重试。建议继续监控 `AI_TIMEOUT`/`AI_CONNECTION_FAILED`。
3. **请求发起前 `workspace.syncDocuments()` 耗时**：本次真实点击到可见约含 5.4s 同步/准备工作（Q2 实测请求开始于点击后 5.42s）；该初始化不属于本次流式/滚动修复，如影响体验建议另行优化。
4. **移动端/真实触摸设备矩阵**：控制器单测覆盖键盘/触摸/滚动条/程序性 clamp；mock 桌面 Chromium 与真实桌面请求已验；未在真机 iOS/Android 上做手势回归，建议后续按需补测。
5. **“回到最新”按钮期间的行为**：仅在用户显式点击后进入 `follow` 到尾部，用户再次滚动立即释放；这是有意设计，非自动跟随。
6. **既有共享核心脏工作区**：本轮保留全部既有未提交修改；未做无关重构。聊天之外页面（如 `workspace-controller.js` 的输入框 `scrollIntoView` 平滑滚动）本次未改，以避免超出聊天滚动范围。
7. **受保护 source 判定范围**：`local-user` 平台预置资料对所有账号生效是既有产品策略；因此“无保护”只在隔离 mock/测试数据中出现。生产账号如果没有平台预置保护来源，原生流式路径仍可工作，但当前生产数据不满足该条件。

### 7.2 回滚方法

本次未修改生产数据库/配置，回滚仅涉及工作区文件：

1. 前端回滚（恢复旧播放/滚动实现）：
   - 删除新增 `frontend/js/ui/chat-scroll.js` 与 `tests/unit/chat-scroll.test.js`；
   - 移除 `frontend/index.html` 的 `js/ui/chat-scroll.js` 引用；
   - 恢复 `frontend/js/app.js`、`frontend/js/services/chat-service.js`、`frontend/js/study-companion.js`、`frontend/js/ui/workspace-views.js`、`frontend/js/ui/views.js`、`frontend/css/workspace.css`、`frontend/css/study-companion.css` 到修改前版本（注意保留此前工作区既有修改，不要 reset 整个工作区；可依据本轮 diff 精确反向应用）。
2. 后端回滚：
   - `backend/xueya/account_scope.py:81` 将 `('content','reasoning','draft')` 改回 `('content','reasoning')`（仅回滚本轮附加的 `draft` 丢弃；不影响原有全局保护）。
   - 删除新增 `tests/python/test_stream_protection_contract.py`；恢复 `tests/unit/chat-ux.test.js`、`tests/unit/qa-frontend.test.js` 的本轮断言（或保留更严格的新测试，如果保留新前端实现则无需回滚）。
3. 本轮验收使用的临时隔离数据副本/脚本（`.tmp/stream_scroll_fix_check.py`、`.tmp/real_stream_scroll_acceptance.py`、`.tmp/real_q2_retry.py`、`.tmp/stream-scroll-fix-browser/`、`.tmp/real-stream-scroll-browser/`、`.tmp/real-stream-scroll-check/` 等）已在验收完成后清理，不影响生产；如需复现可基于本报告参数重建隔离环境。
4. 本报告文件 `docs/qa-auto-rag/STREAM_SCROLL_FIX_REPORT.md` 可保留作为本轮记录；若整体回滚，仅删除新增报告/测试/控制器与脚本引用即可，不触碰既有文档。
