# 学涯 Copilot 流式输出与滚动交互专项诊断报告

日期：2026-12-20
范围：仅诊断与最小复现；未修改正式实现、正式配置、生产数据库或正式服务；未 commit/push。

## 0. 结论速览

| 问题 | 结论 | 根因 |
|---|---|---|
| 问题 1：生成时持续自动滚到底，用户看不到回答开头，期望顶部锚定 | **已确认（代码审查 + mock/真实浏览器复现）** | 主助手 `paintAi()` 每个流式/打字机帧在 `#chatThread` 上执行 `scrollTop=scrollHeight`（`app.js:391-396`），完成时 `finally` 又 `render()` 重建 DOM 并按 `nearBottom<90` 回底（`app.js:216-232, 519-522`）；小涯 `drawMessages()` 在 `busy` 时无条件回底（`study-companion.js:81-86`）。没有任何“回答开头到顶部即停止跟随”的顶部锚定状态。 |
| 问题 2：正常流式输出后，接近完成时正文会重新快速输出一遍 | **已确认（代码审查 + mock 复现 + 2 条隔离真实请求复现）** | ① `AccountBoundaryMiddleware` 只要账号/平台扫描范围内存在任一受保护 source（当前 `local-user` 固定有 178 条），就丢弃所有 `content/reasoning` 帧，仅在 `done` 时合成一条**完整非 markdown `content`**（`account_scope.py:67-89` + `rag_scope_adapter.py:122-220`）；② 前端 `streamReveal` 先把这段完整正文以 64–190 字/秒慢速展示，随后因 `contentUpdates=1、progressive=false` 导致 `skipTypewriter=false`，`app.js:487-493` 清空 `ai.text` 并用 1500ms `typewriter` 从头快速重播。 |

关键澄清：Provider/Agent **没有**发送两次增量正文，也**没有**发现 sanitize/filter 触发第二次全文生成。真实请求确认：普通直答 `modelCalls=1 / ragCalls=0 / embeddingCalls=0`；资料问答 `modelCalls=2 / ragCalls=1 / embeddingCalls=1`（第二轮是 auto-rag tool 的设计内流程，不是第三次重生成）。

---

## 1. 实际滚动控制调用链

### 1.1 滚动容器定位

**主助手**
- 模板：`frontend/js/ui/workspace-views.js:626-687` 生成 `.workspace-chat > .chat-main > #chatThread.chat-thread`；`workspace-views.js:682` 设置 `data-session-id`。
- 滚动容器：`#chatThread`。
- 样式：
  - `frontend/css/workspace.css:17`：`.workspace-chat .chat-thread{min-height:280px;max-height:clamp(280px,55svh,680px);overflow-y:auto;overscroll-behavior:contain}`
  - `frontend/css/chat-history-layout.css:41-54`：`body.history-layout` 下整页 `height:100dvh;overflow:hidden`，`.chat-thread{flex:1;min-height:0;overflow-y:auto}`。
  - `frontend/css/stitch-theme.css:251-294`：最终生效（`index.html:45` 最后加载，`!important`），`.chat-thread{flex:1!important;min-height:0!important;max-height:none!important;overflow-y:auto!important;display:flex!important;flex-direction:column!important}`，无 `justify-content:flex-end`，内容自然从顶部开始。
  - 全仓库搜索 `overflow-anchor` 无结果，未显式启用/禁用原生 scroll anchoring。
- 备用模板 `frontend/js/ui/views.js:26` 的 `#chatThread` 无 `data-session-id`；若走到该模板，`app.js:216` 的 `sameSession` 恒 false，会每次 `render()` 强制回底（潜在风险，当前主流程被 workspace-views 覆盖）。

**小涯**
- DOM/容器：`frontend/js/study-companion.js:42-48`，滚动容器 `[data-companion-messages].companion-messages`。
- 样式：`frontend/css/study-companion.css:30,42-43`；面板 `position:absolute; display:flex; flex-direction:column; overflow:hidden`，消息区 `flex:1; min-height:0; overflow:auto; overscroll-behavior:contain`。与主聊天容器完全独立。

### 1.2 主助手滚动调用链（按执行顺序）

1. **消息发送/流式更新 `paintAi()`** — `frontend/js/app.js:353-405`
   - 每次 `ai.text` 变化（流式 `onFrame`、异步更新、typewriter 回调）都会调用 `paintAi()`。
   - `app.js:381` 每次都重新 `richEl.innerHTML = XueyaRich.render(ai.text, ...) + cursor`（整块正文 DOM 重建）。
   - `app.js:391-401`：
     ```js
     if(t&&!userScrolledUp&&!scrollRafId){
       scrollRafId=requestAnimationFrame(()=>{
         scrollRafId=null;
         if(!userScrolledUp&&t){
           isProgrammaticScroll=true;
           t.scrollTop=t.scrollHeight;
           const activeMsg=body?.closest('.ai-message');
           if(activeMsg){
             const rect=activeMsg.getBoundingClientRect();
             if(rect.bottom>window.innerHeight-24)
               window.scrollBy({top:rect.bottom-(window.innerHeight-24),behavior:'instant'});
           }
         }
       });
     }
     ```
   - 触发条件：`!userScrolledUp && !scrollRafId`，每个几百毫秒/每帧都会进入；只要有新字符就滚到最底，回答起点随内容增长被推出视口。

2. **用户主动滚动保护（仅部分场景生效）** — `frontend/js/app.js:322-350`
   - `app.js:325-326`：`if(isProgrammaticScroll){isProgrammaticScroll=false;return;}` —— 程序性滚动标记在 scroll 处理器里被直接消费并 return，不更新 `userScrolledUp`。
   - `app.js:327-330`：scroll 事件若 `scrollHeight-scrollTop-clientHeight>80` 才置 `userScrolledUp=true`；`<=30` 才复位。
   - `app.js:331-334`：wheel 向上（`deltaY<0`）立即置 `true`；向下且距底 `<=40` 才复位。
   - `app.js:335-338`：touch 仅距底 `>80` 才置 true。
   - `app.js:339-344`：底部按钮点击强制 `userScrolledUp=false; isProgrammaticScroll=true; t.scrollTop=t.scrollHeight`。
   - 风险：`paintAi` 每帧设置 `isProgrammaticScroll=true` 后赋值 `scrollTop`；若高度未变化不一定触发 scroll 事件，标记可能残留为 true，随后用户第一次通过键盘/滚动条/触摸滚动产生的 scroll 事件会被 `app.js:325` 吞掉，不设置 `userScrolledUp`，下一次 rAF 将视口拉回底部。滚轮上滑在 mock 中可成功保持上滚位置（见 §3.2）。

3. **整页 `render()` 的滚动恢复** — `frontend/js/app.js:202-232`
   - `app.js:216`：
     ```js
     const prior=$('#chatThread'),
       sameSession=prior?.dataset.sessionId===state.sessionId,
       scrollTop=prior?.scrollTop||0,
       nearBottom=!prior||prior.scrollHeight-prior.scrollTop-prior.clientHeight<90;
     ```
   - `app.js:218`：`$('#spaceContent').innerHTML=renders[state.view]()` 全量重建。
   - `app.js:232`：
     ```js
     const thread=$('#chatThread');
     if(thread)thread.scrollTop=!state.messages.length?0:!sameSession||nearBottom?thread.scrollHeight:scrollTop;
     ```
   - 触发：视图切换、会话切换、初始化、完成后的 `finally render()`、推荐问题返回后的 `render()` 等。
   - 冲突：`nearBottom<90` 阈值与 `updateScrollState` 的 `>80` 不一致（`80<dist<90` 时用户已被视为上滚，但 `render()` 仍强制回底）；且该逻辑不考虑 `userScrolledUp`。

4. **完成/异常 finally 强制回底** — `frontend/js/app.js:501-525`
   - `app.js:503-511` 取消 `scrollRafId`、隐藏 bottom 按钮、移除 scroll/wheel/touch 监听。
   - `app.js:516` `state.pending=false`；`app.js:519` 如果仍在 ask 视图则 `render()`（重建 `#spaceContent`）。
   - `app.js:520-523`：
     ```js
     if(!userScrolledUp){
       const currThread=$('#chatThread');
       if(currThread)currThread.scrollTop=currThread.scrollHeight;
     }
     ```
   - 与 `paintAi` 的 rAF、`render()` 的 `nearBottom` 形成多机制同时回底；且 `render()` 会替换 DOM，破坏滚动锚点节点。

5. **推荐问题返回后再 `render()`** — `frontend/js/app.js:472-480`
   - 回答完成后 `/api/agent/suggestions` 异步返回并更新建议，若 `state.view==='ask' && !#spacePage.hidden` 再调用 `render()`，再次触发 `app.js:216-232` 的滚底判定。

6. **其他与主问答相关的滚动/输入框滚动**
   - `frontend/js/app.js:258` route 切换调用 `scrollTo({top:0,behavior:'instant'})` / 首页 section `requestAnimationFrame(...scrollIntoView())`（整页滚动，不是 `#chatThread`）。
   - `frontend/js/workspace-controller.js:242,287,313,350` 分支/侧栏/追问交互对 `#chatInput` / `#sidebarAskInput` 调 `scrollIntoView({behavior:'smooth',block:'center'})`；`283` 行 setTimeout 50ms 执行；目标是 composer，但滚动外层页面/祖先容器。
   - `frontend/js/app.js:517` 排队问题 finally 中 80ms 后启动新一轮 `askNow`，重置 `userScrolledUp=false`。

### 1.3 小涯滚动调用链

- `frontend/js/study-companion.js:81-87` `drawMessages()`：
  ```js
  const list = find('[data-companion-messages]'), nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 60;
  list.innerHTML = messages.length ? messages.map(...).join('') : ...;   // 整块重建
  ...
  if (nearBottom || busy) list.scrollTop = list.scrollHeight;
  ```
- `study-companion.js:98` 发送前 `busy=true; drawMessages()`；`:100` 每个流式 `onUpdate` 修改 `answer.text` 后 `drawMessages()`；`:128` finally `busy=false` 后再 `drawMessages()`。
- 关键：`|| busy` 使生成期间**无条件**每次重绘都滚到底，完全忽略用户是否上滚；没有 `scroll/wheel/touchmove` 监听、没有 `userScrolledUp`、没有回到最新按钮；每次更新全量替换 `list.innerHTML`，破坏任何锚点。
- `study-companion.js:160` resize 监听只 `placeDock()/savePreferences()`，不直接改滚动；无 MutationObserver/ResizeObserver/rAF 触发滚动。

### 1.4 全仓库滚动调用检查结果（聊天链路外）

未发现 MutationObserver/ResizeObserver 在聊天链路里触发滚动；`experience.js:15` 只观察服务菜单，`chat-history-layout.js` resize 只改侧栏宽度。其他页面独立滚动/scrollIntoView 调用（与主聊天/小涯隔离，仅列出供排除）：
- `frontend/js/algorithm-lab.js:2648`
- `frontend/js/course-center.js:1733,1776-1777,2022`
- `frontend/js/course-graph.js:556`
- `frontend/js/courses-workspace.js:801,853,1646,1656`
- `frontend/js/exam408-center.js:623,1182,1352,2022,2064,2106,2132`
- `frontend/js/filter-select.js:104-106,142`
- `frontend/js/home-motion.js:147,152`
- `frontend/js/learning-orbit.js:88-131`
- `frontend/js/learning-route.js:26,74`
- `frontend/js/plan-workbench.js:643-645,662`
- `frontend/js/practice-view.js:97,527-542,785,951-975,1637-1655,1863`
- `frontend/js/study-quiz.js:182`
- `frontend/js/selection-menu.js:376`
- `shared` 中无滚动调用。

---

## 2. 实际流式输出及消息渲染调用链

### 2.1 主助手前端（`chat-service.js` + `app.js`）

1. **请求与消息对象**
   - `frontend/js/app.js:316-318`：每次发送创建新 `ai` 消息对象（`crypto.randomUUID()`）并 push 到 `state.messages`；没有独立“草稿消息 ID”，草稿只是同一 `ai` 对象的 `draft` / `organizing` 字段。
   - `app.js:319-320`：设置 `renderHold` 防止流式期间全局 `render()`；但 `renderHold` 只按 `view+sessionId` 判断，且从非 ask 视图触发时 hashchange 异步可能导致未及时设置（潜在 DOM 重建风险）。
   - `app.js:355` `paintAi()` 通过 `$$('#chatThread .ai-message .message-body').at(-1)` 定位最后一条 AI 消息，不按 `ai.id`/`data-message-index` 定位；如果期间 DOM 被重建/顺序错位存在写错目标风险。

2. **SSE 接收** — `frontend/js/services/chat-service.js:263-368`
   - `chat-service.js:279-283`：单次 `fetch` + `shared/agent/sse.js` 的 `readSSE(response.body)`；无 EventSource 重连、无 `Last-Event-ID` 历史重放；`shared/agent/sse.js:10-41` 单 reader，结束/异常 finally `reader.cancel()`。
   - 事件分发：
     - `workflow`（`chat-service.js:298-310`）：更新 `progress`；`event.resetAnswer===true` 时清空 `content/plainContent/parsedAnswer/lastAnswer/reasoning/draft/streamMode/streamMarkdown/contentUpdates` 并通知 `{answer:'',reasoning:''}`；其他 workflow 通知进度。
     - `draft`（`284-297`）：累积到 `draft`，通知 `draft:true`；`applyStreamUpdate`（`chat-service.js:409-430`）对 `draft:true` 只设 `organizing=true`，不写正文；`app.js:428` 因 `draft!==true` 条件不会把 draft 交给 streamReveal。
     - `content`（`322-345`）：按 `streamMode` 二选一累积：JSON 模式累计 `content += event.text` 并用 `parseStreamingAnswer(content)` 取解析值；markdown 模式累计 `plainContent += event.text`；`value!==lastAnswer` 时 `contentUpdates++` 并 `notify({answer:value,reasoning})`。**未发现累积文本与增量文本混用**（两种模式互斥）。
     - `reasoning`（`346-351`）：可能以 `answer:''` 触发 `notify`，`app.js:428` 条件 `(streamReveal||update.final!==true)` 会提前创建 `streamReveal`（其 target 为空）。
     - `error`（`283/356-368`）：有部分正文则返回 `answerStatus:'partial'`、`progressive:true`；`incompleteStatus` 会令 `skipTypewriter=true`，不二次打字。
     - `done`（`311-321`）：
       ```js
       const base=success(event,catalog);
       completed={...base,
         streamed:contentUpdates>0,
         contentUpdates,
         progressive:streamMarkdown||contentUpdates>1,
         ...};
       if(drafting){...notify({answer:completed.answer,draft:false,final:true,reasoning});}
       else if(completed.streamed&&completed.answer!==lastAnswer){
         notify({answer:completed.answer,streamed:true,final:true,reasoning});
       }
       break;
       ```
   - `drafting` 期间若同时收到校验后的 `content`，`chat-service.js:342` 仍会按 `drafting?{draft:true}:...` 通知且 `drafting` 不清零，存在正文被当作草稿延迟到 done 才显示的条件（与主复现无关，但应列为次要风险）。

3. **streamReveal（流式平滑显示）** — `frontend/js/services/chat-service.js:454-500` + `app.js:406-446`
   - `createStreamReveal` 参数：`baseCps=64`, `maxCps=190`, `freeBacklog=80`, `intervalMs=50`。
   - `tick()` 每 50ms 按 `cps = min(190, 64 + max(0, backlog-80)*0.6)` 推进可见字符；`emit()` 回调 `app.js:413-417` 写 `ai.text=text; paintAi()`。
   - `setTarget(value)`：`if(!value.startsWith(visible())){shown=0;carry=0;lastAt=0;}`；即如果新 target 不是当前可见前缀（如 resetAnswer 清空、最终答案改写前缀、重新从头播放），会从 0 重播。
   - `app.js:425-445 onUpdate`：
     - 只要 `typeof update.answer==='string' && update.draft!==true && (streamReveal || update.final!==true)`：
       - 确保 `streamReveal` 存在；
       - 除非 `update.final===true && update.streamed===true`，否则 `reveal.setTarget(update.answer)`；
       - 其余字段走 `applyStreamUpdate`。
     - 之后 `paintAi()`。
   - 流结束后 `app.js:447-450`：非 hidden 页面执行 `await streamReveal.drain(controller.signal)`，等待 reveal 把 target 按速度播完。

4. **done 后的最终展示与二次打字机** — `app.js:451-496`
   - `app.js:463-482` 将 `done` 的最终字段（`sources/engine/answerStatus/verification/...`）合并到 `ai`，`paintAi()`。
   - `app.js:487`：
     ```js
     const skipTypewriter =
       incompleteStatus ||
       result.model==='local-conversation' ||
       (result.streamed===true && (result.progressive===true || Number(result.contentUpdates)>1));
     ```
   - `app.js:488-494`：
     ```js
     typing=true;
     if(typewriter&&!ai.failed&&!ai.cancelled&&!skipTypewriter){
       ai.text='';
       paintAi();
       await typewriter.start(finalAnswer,partial=>{ai.text=partial;paintAi();},{signal:controller.signal});
     }else ai.text=finalAnswer;
     typing=false;
     ai.text=finalAnswer;
     paintAi();
     ```
   - `createTypewriter`（`chat-service.js:377-405`）：默认 `intervalMs=40,totalMs=1500`；按剩余字符数分帧，每帧 `ceil(remaining/frames)` 个字符，固定约 1.5s 播完整个最终答案。**在 `skipTypewriter=false` 时，前面 streamReveal 已经显示过正文，这里会先把 `ai.text=''` 清空并 `paintAi()`，再用 1.5s 从头重播**。

5. **DOM 重建与清理**
   - 流式期间 `paintAi()` 只重写 `.rich-content.innerHTML`（`app.js:381`），但每帧仍全量重建正文节点；不会重新创建整个 `.ai-message`。
   - 完成/异常 `finally`：`app.js:501-525` 取消 reveal、取消 rAF、移除 scroll/wheel/touch 监听、`state.pending=false`、`persist()`，最后 `app.js:519` `render()` 全量替换 `#spaceContent.innerHTML`（`app.js:218`），重建所有消息 DOM。mock 中用 WeakMap 标记检测到完成时 `.ai-message` 元素 ID 从 1 变为 2（见 §3）。
   - `render()` 期间流式更新被 `renderHold` 拦截（`app.js:201-204`），但完成后的 finally 不受拦截，是正常流程中的 DOM 重建；suggestions 回调（`app.js:474-480`）可能再 `render()` 一次。
   - 未发现重复脚本加载、重复 mount、重复全局监听或 SSE 重放；`index.html` 中相关脚本各加载一次；`study-companion.js:163-166` destroy 后重建。
   - 安全/Markdown/引用：`frontend/js/ui/rich-content.js:51-69` 为纯函数渲染，不改消息状态；`app.js:381` 每帧基于当前 `ai.text` 渲染；`app.js:463` 到完成时才赋 `ai.sources`，使 `allowedUrls` 从空变为有值，链接在最终渲染才可点击（结束视觉变化，不是重复播放）。后端 `sanitize_citations` / `filter_unsupported_citations` 只改最终 `done.answer`，不会发第二次模型请求；但 `done.answer` 与流式正文不同会导致最后覆盖替换或触发 `setTarget` 前缀不一致重置（次要风险）。

6. **`resetAnswer` 全部来源**
   - 后端主助手 auto-rag 混合流：`backend/xueya/agent.py:892-896`（第一轮 `announced=True` 已输出正文且随后收到 `tool_calls` 时发 `workflow.resetAnswer=true`）。
   - 小涯 auto-rag：`backend/xueya/companion_stream.py:200-203`（第一轮 `raw_first` 非空且收到 `tool_payload` 时发 reset）。
   - 通用 fallback：`backend/xueya/rag_fallback.py:45` 与 `:98`（`stream_general_fallback` 开始/失败）；但当前 `Agent.workflow` 只在 `mode!='ask'` 调用 `with_general_fallback`，而 `rag_fallback.eligible` 要求 `mode=='ask'`，在 ask 路由下实际不可达。
   - 旧的 draft reset（`agent.py:2310` 的 draft `reset:true`，非 workflow resetAnswer）主要属于旧 learning stream 路径；当前主 ask 走 policy_stream/auto-rag。
   - 前端处理：`chat-service.js:300-304` 收到 resetAnswer 清空所有累积缓冲并通知空正文；`app.js:431` 将 reveal target 设为空，`createStreamReveal.setTarget('')` 可见前缀不匹配 -> `shown=0` 清空；小涯 `app.js:103-106` 重置 `text=''` 并重绘。**普通直答没有工具调用时不会触发 resetAnswer**。

### 2.2 小涯前端流式链路

- `frontend/js/app.js:81-145` `askCompanion`：
  - `:96-131` 请求 `/api/learning/space/companion/stream`，`XueyaSSE.readSSE` 累积 `text += event.text`，每次 `onUpdate({answer:text})`（`:110-111`）。
  - `:103-106` 收到 `workflow.resetAnswer` 清空 `text` 并通知空正文。
  - `:112-123` 收集 `done.reply`，循环结束后 `normalizeReply(finalReply)`；若 `answer.answer !== text` 则额外 `onUpdate({answer:answer.answer})` 后返回。
  - `:124-137` 流结束无 done 但有 `text` 返回 partial；只有无流式/失败才回退 `/companion/chat`（非流式）或 `askInline` -> `/api/agent/stream`。
- `frontend/js/study-companion.js:81-87` `drawMessages` 每次都整块重建 `list.innerHTML` 并用 `XueyaRich.render`；`send`（`:91-128`）`onUpdate` 直接 `answer.text=update.answer; drawMessages()`，未过滤 `draft:true`；没有 streamReveal/typewriter。因此小涯主链路没有“慢+快”双动画，但若发生 `resetAnswer` 或 done 最终答案替换会整块重绘/短暂清空；受保护中间件下小涯 `done.reply` 没有顶层 `answer`，不会合成 content（`account_scope.py:82` 条件不满足），前端在 done.reply 到达时一次性显示完整答案，无二次慢/快动画。

### 2.3 后端流式协议调用链

1. **Provider 增量输出** — `backend/xueya/provider.py:279-311`
   - 逐条解析上游 SSE `delta.content` / `delta.reasoning_content`，转为 `{type:'content'|'reasoning', text: <delta>, model}`；`tool_calls` 在 239-277 累积、349-351 一次性发出；`[DONE]` 后忽略后续帧（317-329）。`provider.stream` 是增量 delta，不做全文快照重发；`_mapped_transport`（146-167）仅做错误码映射，无自动重试。

2. **主 `/api/agent/stream` 包装** — `backend/xueya/app.py:270-313`
   - `task.startswith('agent')` -> `agent.workflow(value)`；`/api/ai*` -> `agent.direct(...)`。
   - `app.py:290-291` 在流式响应前构造一次 `public_api_projector(app.state.platform, ...)`；`:297` 对每个事件 `public(event)` 投影，再返回 `ClosingStreamingResponse`。

3. **Agent 正文事件格式**
   - 普通 augmented/auto-rag direct/tool 第二轮：`agent.py:786-811, 986-1016, 1746-1788`：
     - 首个 `content` 是 `{"answer":"` 开头 JSON 字符串片段，后续是 JSON 转义增量片段，结束 `close_content()`（`'"}'`）。
     - 事件带 `format:'markdown'`（`agent.py:758-759, 811, 1016, 1750-1751`）。
     - 最终 `done` 带完整清洗后的 `answer`（`agent.py:866-887, 1046-1054, 1806-1808`）。
   - `Agent.direct(stream=True)`（`agent.py:399-413`）：不 yield 流式正文，仅结束发一条 `verified_content(result)` 完整 JSON `content`（`agent.py:167-168`）再发 `done`。
   - strict（`agent.py:1942-1968, 2016-2027`）：生成期间不发布正文，核验完成后 `verified_answer_chunks(result)`（`agent.py:190-202`）按行发最终正文分片（**无 `format` 字段**），再发 `done`。
   - 系统指南（主助手）：`agent.py:1499-1536` 仅 `workflow` + `done`（无 content）。
   - 小涯：`companion_stream.py:60-81` 通用直答透传 plain text 增量 content；`companion_stream.py:163-180, 257-304` auto-rag direct/tool 同样透传 plain text 增量并在 `done.reply` 给完整答案；系统指南 `companion_stream.py:31-39` 命中时发一条完整 answer 的 content 再发 done.reply（若模型不可用则仅本地确定性 answer 在 done.reply）。

4. **HTTP 边界受保护投影（问题 2 主因）**
   - `backend/xueya/rag_scope_adapter.py:122-220` `public_api_projector`：
     - `:126-154` 扫描 `for user in dict.fromkeys((owner, platform.user_id))` 下**所有课程**，收集所有受保护 document/source 及 `quotes`；`platform.user_id` 固定 `'local-user'`（`backend/xueya/platform.py:18`）。
     - `:220` `project.has_protected_sources = bool(sources)`。
     - 因此只要扫描范围内（含 `local-user` 的栈与队列知识库 178 条 source）存在受保护资料，所有账号/所有请求都会得到 `has_protected_sources=True`，与本次请求是否 RAG、是否引用受保护资料无关。
   - `backend/xueya/account_scope.py:67-89` `AccountBoundaryMiddleware` 处理 `text/event-stream`：
     ```python
     if value.get('type') in ('content', 'reasoning'):
         continue
     if value.get('type') == 'done' and isinstance(value.get('answer'), str):
         content = {'type': 'content', 'text': json.dumps(
             {'answer': value['answer'], 'sources': value.get('sources', [])},
             ensure_ascii=False), 'model': value.get('model')}
         lines.append(b'data: ' + json.dumps(content, ensure_ascii=False).encode() + b'\n\n')
     ```
     - 所有原始 `content/reasoning` 帧被丢弃，`workflow` 进度帧保留；`done` 前额外合成一条**没有 `format` 字段**的完整 JSON `content`，随后仍发送原始 `done`（也含完整 `answer`）。
     - 双重开销：`app.py:291` 构造一次 projector + 每事件 `app.py:297` 投影一次；`account_scope.py:60-61` 又构造一次 + 每帧再投影一次；`public_api_projector` 无缓存，且对字符串逐 quote 做子串检查（`rag_scope_adapter.py:157-179`），会造成额 CPU/首字延迟（本轮实测原生产页面加载/请求曾出现明显 CPU 消耗与健康检查延迟）。

5. **是否存在不必要第二次模型生成**
   - 真实请求确认（§3.3）：普通直答 `modelCalls=1`，`ragCalls=0`，`embeddingCalls=0`；资料问答 `modelCalls=2`（第一轮 tool 决策 + 第二轮回答，设计内），`ragCalls=1`，`embeddingCalls=1`；没有第三次全文生成。
   - 其它可能额外调用（非本次复现主因，但需知晓）：
     - done 后 `/api/agent/suggestions` 一次小模型 `generate`（`agent.py:2386-2410`，前端 `app.js:472-479`）。
     - strict 模式 `EvidenceReviewer` 核验（默认 `review_shards=2`，最多并发 2 个 `provider.generate`）与 repair（`answer_repair_enabled` 默认 1，最多 1 次）——用于证据核验/摘录修复，不是重写全文（`evidence_review.py:47-111`、`answer_repair.py:142-146`、`agent.py:1942-1994`）。
     - companion 流式异常且中间件丢弃所有 content 后，前端 `app.js:132-137` 可能回退 `/companion/chat` 再发起一次模型调用（潜在异常放大点）。
     - auto-rag `tool_calls` 第二轮与 `resetAnswer` 是设计内的“决策→检索→回答”，不是重复生成；普通直答不会触发 `resetAnswer`。

---

## 3. 完整事件时间线（mock 优先 + 真实请求确认）

复现环境：隔离临时数据目录 + 真实前端/Playwright headless Chrome + mock 流式 Provider（无真实 API）；真实确认使用隔离临时 app + 真实配置中的 DeepSeek/Moark（仅 2 条请求，未触碰生产数据库/配置/服务）。浏览器注入仪器记录：`fetch` SSE 原始事件（相对点击时间 ms）、`.ai-message .rich-content` DOM 长度/元素身份、`#chatThread` scrollTop/scrollHeight/clientHeight、消息顶部 viewport 位置。答案 1458 字（普通直答）/1443 字（带引用资料回答），每 120ms 一个 chunk，共 10 chunk。

### 3.1 Mock：普通直答（无受保护资料账号）

- 模型/检索：`modelCalls=1`，`ragCalls=0`，`embeddingCalls=0`。
- 后端 SSE 事件时间线（相对点击）：
  - `t=107.9ms workflow generate running`
  - `t=241.3..1359.0ms` 12 个 `content` JSON 增量帧（len 165/154/…/110），均为 `format:'markdown'`
  - `t=1359.1ms content '"}'`（len=2）
  - `t=1370.0ms workflow generate completed`
  - `t=1370.0ms done answerLen=1458, answerStatus=answered, engine=general-chat, sources=0`
- 前端时间线：
  - 首个可见文本 `t=316ms`（chars=5）
  - 单调增长到 `t=9554ms` chars=1458（**无字符回退、无二次重播**）
  - `t=9554ms` DOM 元素 id 1→2（完成 finally `render()` 重建），`stop` 变 false，文本保持1458
  - `streamReveal` 实际把 1.35s 的后端流拉长到 ~9.2s 显示（baseCps=64/maxCps=190 的平滑限速）；因 `contentUpdates>1`/`streamMarkdown=true`，`skipTypewriter=true`，未执行 typewriter 二次播放。
- 滚动：`scrollTop` 0→12→48→84→…→751→787（一直跟随 `scrollHeight`），消息顶部 `msgTop` 249→237→…→-538（回答开头已滚出视口上方）。

### 3.2 Mock：普通直答 + 用户滚轮上滚

- 后端事件同上（1 次模型）。
- 用户在 `t=1935ms` 对聊天区域 `wheel(0,-1500)`：
  - `scrollTop` 从 175（t1687）→ 0（t1962），此后直到 t9534 始终为 0；文本继续增长到1458。
  - 说明通过 **wheel 向上** 会触发 `onWheel` 置 `userScrolledUp=true`，`paintAi` 的 rAF 跟随停止，手动上滚后可停在开头；但此前 0–1.9s 仍会自动滚底，且没有“开头到顶部自动停跟”的顶部锚定逻辑。键盘/滚动条/触摸场景受 `isProgrammaticScroll` 吞事件与阈值问题影响，见 §1.2/§4。
- Mock 资料问答 + 用户滚轮同样在 `t=2100ms` 上滚后 `scrollTop` 0 保持到结束；此前同样跟随到底。

### 3.3 Mock：受保护资料账号（复现问题 2）

**普通直答（保护资料存在但本次无 RAG）**
- 模型/检索：`modelCalls=1`，`ragCalls=0`，`embeddingCalls=0`。
- 后端 SSE 事件：
  - `t=96.6ms workflow generate running`
  - `t=1348.2ms workflow generate completed`
  - `t=1348.7ms content len=1527, format=null`（**仅一条完整 JSON `{"answer":"...","sources":[]}`，无增量**）
  - `t=1348.7ms done answerLen=1458, answered`
- 前端时间线：
  - `t=1431ms` 首字 chars=9（`streamReveal` 开始对完整 target 慢速显示）
  - `t≈10.5s` 第一次慢速显示到 chars=1457（约 9.1s）
  - `t=10535→10602ms` **chars 1457 → 39**（`app.js:490 ai.text=''` 后 typewriter 从头开始）
  - `t=10602→12292ms` chars 39→…→1458，约 **1.69s 快速重播完成**
  - `t=12292ms` DOM id 1→2，stop=false
- 滚动：随第一次慢显 `scrollTop` 31→…→751；重播清空时 `scrollTop` 跳回 0，随后再次跟到 787，`msgTop=-538`。

**资料问答（auto-tool）**
- 模型/检索：`modelCalls=2`（第1次 tool 决策无正文 chunk，第2次 10 个内容 chunk），`ragCalls=1`，`embeddingCalls=0`（mock 无 embedding）。
- 后端 SSE：`t=95.8ms generate running` → `t=234.2ms tool/retrieve running` → `t=243.5ms retrieve completed(1源)/generate running` → `t=1493.8ms validate completed` → `t=1493.8ms content len=1560 format=null` → `t=1493.8ms done answerLen=1443, sources=1, engine=augmented-rag`。
- 前端：首字 `t=1579ms`；慢显到 `t=10576ms` chars=1440；`t=10637ms` 重置为 38；`t=12320ms` 重播回 1443（约 **1.68s**）；用户滚轮上滚后 `scrollTop` 保持 0，未再被拉底（滚动保护在 wheel 情况下生效）。

### 3.4 真实请求确认（2 条，隔离环境）

**Q1 普通直答：`什么是冒泡排序？`**
- 后端 SSE 事件：
  - `t=3263ms workflow generate running`（前端请求前处理/等待后开始）
  - `t=9392ms workflow generate completed`
  - `t=9402.5ms content len=1416, format=null`
  - `t=9402.5ms done answerLen=1327, engine=general-chat, sources=0`
  - `timings: modelCalls=1, ragCalls=0, embeddingCalls=0, totalMs=7641.81`
- 前端 DOM/滚动：
  - 首字 `t=9475ms` chars=7；慢显至 `t=17877ms` chars=1145
  - **`t=17877→17936ms` chars 1145→33**；随后约 **1.72s** 快速重播，`t=19652ms` 达到最终 DOM 可见长度 1148（Markdown 渲染后长度），DOM id 1→2、stop=false
  - `scrollTop` 0→38→…→1586，`msgTop` 249→-1337（持续跟底，开头滚出视口）

**Q2 资料问答：`根据课程资料解释冒泡排序。`**
- 后端 SSE 事件：
  - `t=264ms workflow generate running`
  - `t=1580ms workflow tool/retrieve running`
  - `t=18827ms workflow retrieve completed`（找到 4 个相关原文片段；真实检索/Embedding 耗时约17.2s）
  - `t=18827ms workflow generate running`（第二轮模型）
  - `t=25720ms workflow validate completed`
  - `t=25731ms content len=1594, format=null`
  - `t=25731ms done answerLen=1406, engine=augmented-rag, sources=2`
  - `timings: modelCalls=2, ragCalls=1, embeddingCalls=1, queryCacheHits=0, totalMs=25606`
- 前端 DOM/滚动：
  - 首字 `t=25789ms` chars=7；慢显至 `t=34648ms` chars=1241
  - **`t=34648→34684ms` chars 1241→31**；约 **1.7s** 快速重播，`t=36390ms` 达到最终 DOM 长度 1243，DOM id 3→4，stop=false
  - `scrollTop` 0→2053→…→3678，`msgTop` 218→-1407（持续跟底，开头滚出视口）

**真实请求与 mock 的共同结论**：两条真实请求都在 `done` 前收到**单条无 format 完整 content**（受保护资料中间件生成），没有增量 content 事件；前端都复现“慢速 reveal（约8.4–8.9s）→清空→约1.7s 快速 typewriter 重播”。真实请求未产生额外第三次模型调用，RAG/Embedding 次数分别与路径匹配。

---

## 4. 两个问题的已确认根因与待验证假设

### 4.1 问题 2：完成时正文快速重播（已确认）

**已确认主因链（代码 + mock + 真实请求三方一致）**

1. `local-user` 账号下存在受保护《栈与队列知识库》（178 条 source）；`public_api_projector` 对所有账号扫描 `owner` 与 `platform.user_id='local-user'` 所有课程，`has_protected_sources=bool(sources)` 恒为 true。
2. `AccountBoundaryMiddleware` 丢弃所有 `content/reasoning` 帧，只在 `done` 前合成**一条完整、无 `format` 的 JSON `content`**，随后仍发送带完整 `answer` 的 `done`。
3. `chat-service.js:322-343` 收到这一条完整 content：`contentUpdates` 只到 1，`streamMarkdown=false`，`progressive=false`；`app.js` 的 `streamReveal` 以 64–190 字/秒慢速播放全文（第一次慢）。
4. `done` 完成后 `skipTypewriter=false`（`app.js:487`）→ `app.js:490 ai.text=''` 清空 → `typewriter.start(finalAnswer)`（默认 `totalMs=1500`，`chat-service.js:377`）在约 1.5–1.7s 内从头播放到全文（第二次快）。
5. 真实请求只有 `modelCalls=1`（直答）或 `modelCalls=2`（auto-tool 设计内两轮），没有第二次全文模型生成；`sanitize_citations`/`filter_unsupported_citations` 也不重发 content。

**次要/潜在触发条件（未作为本次主因，但会加重或产生类似现象）**
- 任何产生 `streamed=true, contentUpdates=1, progressive=false` 的路径：`Agent.direct(stream=True)` 的单条 `verified_content`、strict `verified_answer_chunks` 单行回答、旧 learning stream 单条 content、通用 fallback 单 chunk 等，都会触发同样 `skipTypewriter=false` 的二次打字机。
- `streamReveal.setTarget` 的 `!value.startsWith(visible())` 重置：若最终 `done.answer` 因引用清理/编号重排/前缀变化而 setTarget，可能从 0 重播；在 `final:true & streamed:true` 分支会跳过 setTarget，但最终覆盖仍可能造成视觉替换。
- `workflow.resetAnswer`（auto-rag 混合流第一轮已有正文后收到 tool_calls、companion auto-rag、理论 fallback）：会清空并重播；普通直答不会触发，本次 mock/真实直答无 resetAnswer。
- 若在 `resetAnswer` 之后的第一轮/第二轮累计正文被保护中间件丢弃，reset 进度帧仍到达但正文要到 done 才出现；若模型/前端错误触发 companion 回退 `/companion/chat`，可能产生非预期再次模型调用（需日志监控，非本次复现）。

**待验证/建议观测**
- 在生产账号上抓取一次带 `format` 字段的 SSE 原始事件与 `done` 是否仍只有单条合成 content（受保护中间件是否覆盖所有账号，代码上已确定是，只需确认线上部署版本）。
- 用户是否在无受保护资料账号（或关闭保护投影的环境）也看到双播；若仅在现有生产账号看到，与本文主因完全吻合。

### 4.2 问题 1：持续滚到底 / 无顶部锚定（已确认）

**已确认主因**

1. 主助手 `paintAi()` 每帧 `t.scrollTop=t.scrollHeight`（`app.js:391-396`），并额外 `window.scrollBy` 滚动整页（`:400`）；`#chatThread` 没有顶部锚定状态，回答开头随高度增长被推出视口（mock `msgTop=-538`，真实 `msgTop=-1337/-1407`）。
2. 完成 `finally render()`（`:519`）全量替换 `#spaceContent` 后按 `nearBottom<90` 滚底（`:216,232`），并可能再直接 `currThread.scrollTop=scrollHeight`（`:520-522`）；推荐问题回调还可能再 `render()`（`:479`）。
3. 小涯 `drawMessages()` 使用 `if(nearBottom || busy) list.scrollTop=list.scrollHeight`（`study-companion.js:86`），生成期间 `busy=true` 无条件滚底，用户无法上滚阅读；且每次更新整块重建消息列表（`:83`）。
4. 每帧全文重写 `richEl.innerHTML`（`app.js:381`）/小涯 `list.innerHTML`（`:83`），DOM 节点销毁重建，浏览器原生 scroll anchoring 无法稳定保持位置；全仓库未显式使用 `overflow-anchor`。

**用户上滚仍可能被拉回的原因**
- `isProgrammaticScroll` 在 scroll 监听中一消费就 return（`app.js:325-326`）；若程序性赋值未产生 scroll 事件，标记残留，会吞掉用户第一次键盘/滚动条/触摸滚动，`userScrolledUp` 未置位，下一次 rAF 又被 `scrollTop=scrollHeight` 拉回。
- `render()` 的 `nearBottom<90` 与 `onScroll` 的 `dist>80` 阈值不一致，`80<dist<90` 时会被误判回底；`render()` 本身不看 `userScrolledUp`。
- 实测 **wheel 上滚** 在 mock 中可停在上方（`scrollTop` 保持 0）；但只是手动上滚临时保护，不是“回答开头到达顶部附近自动停止跟随”的顶部锚定；键盘/滚动条/触摸等路径未逐一浏览器复现，属于代码级待验证风险。
- 小涯完全没有上滚保护和 scroll 监听，`busy` 期间必被拉到底。

---

## 5. 关键代码位置与片段

| 作用 | 文件/行号 | 片段/说明 |
|---|---|---|
| 主助手跟底滚动 | `frontend/js/app.js:391-401` | `if(t&&!userScrolledUp&&!scrollRafId){ ... isProgrammaticScroll=true; t.scrollTop=t.scrollHeight; ... window.scrollBy(...) }` |
| 主助手滚动状态/监听 | `frontend/js/app.js:322-350` | `updateScrollState`、`onWheel`、`onTouch`、`showScrollBottomButton`，`isProgrammaticScroll` 直接 return |
| 整页 render 滚底 | `frontend/js/app.js:216-232` | `nearBottom<90`；`!sameSession||nearBottom ? scrollHeight : scrollTop` |
| 完成 finally 回底/DOM 重建 | `frontend/js/app.js:519-522` | `render(); if(!userScrolledUp){currThread.scrollTop=currThread.scrollHeight;}` |
| 每帧重写正文 DOM | `frontend/js/app.js:381` | `richEl.innerHTML = XueyaRich.render(ai.text,...)+cursor` |
| 流式 reveal 创建/回调 | `frontend/js/app.js:406-420, 427-450` | `ensureStreamReveal`；`reveal.setTarget`；`await streamReveal.drain` |
| 双动画判定 | `frontend/js/app.js:487-496` | `skipTypewriter=...`; `ai.text=''; paintAi(); await typewriter.start(...)` |
| 打字机参数 | `frontend/js/services/chat-service.js:377-405` | `createTypewriter({intervalMs=40,totalMs=1500,...})` |
| Stream reveal 速率/reset | `frontend/js/services/chat-service.js:454-500` | `baseCps=64,maxCps=190`；`setTarget` 非前缀 `shown=0`；`drain/snap/cancel` |
| SSE 事件/累计值 | `frontend/js/services/chat-service.js:298-351` | `resetAnswer` 清空状态；`content` 按 `streamMode` 累积、`contentUpdates++`；`done` 计算 `streamed/progressive` |
| 小涯滚动/重绘 | `frontend/js/study-companion.js:81-87` | `list.innerHTML=...`；`if(nearBottom || busy) list.scrollTop=list.scrollHeight` |
| 小涯流式/完成 | `frontend/js/app.js:81-145`、`study-companion.js:91-128` | `text += event.text; onUpdate({answer:text})`；`done.reply` 差异再 onUpdate；无 typewriter |
| Provider 增量 | `backend/xueya/provider.py:279-311` | `delta.content`/`reasoning_content` 逐块 `{type:'content'|'reasoning',text,...}` |
| JSON 包装 content | `backend/xueya/agent.py:758-759, 786-811, 986-1016, 1746-1788` | 增量 JSON 片段 + `format:'markdown'`；`close_content()` |
| `resetAnswer` | `backend/xueya/agent.py:892-896`、`companion_stream.py:200-203`、`rag_fallback.py:45/98` | auto-rag 已有正文后 tool call / fallback；普通直答不触发 |
| 受保护资料全局判定 | `backend/xueya/rag_scope_adapter.py:122-154, 220` | 扫描 `(owner, platform.user_id)` 所有课程，`has_protected_sources=bool(sources)` |
| 丢弃 content + 合成 content | `backend/xueya/account_scope.py:67-89` | `if value.type in ('content','reasoning'): continue`；`done.answer` -> 一条无 format content JSON |
| 双重投影 | `backend/xueya/app.py:290-297`、`account_scope.py:60-75` | 每次请求/每帧两次 projector/投影，全部 content 丢弃前仍执行 |
| 真实 `done`/路径 | `backend/xueya/agent.py:866-887,1046-1054,1806-1808` | done 完整 `answer` + `sources`；普通路径无额外生成 |

---

## 6. 推荐最小修复方案（暂不实施，等待审阅）

> 原则：不得通过全局关闭原文保护来“修”速度；安全保护仅对**真实包含/引用受保护资料的请求**生效，普通无 RAG 直答正常流式；不改模型供应商、不引入框架/新模型。

### 6.1 问题 2 修复（优先，收益最大）

**后端（保留安全边界的前提下缩小缓冲范围）**
1. 把“是否需要缓冲 content”从账号/平台全局 `has_protected_sources` 改为**按请求/响应实际内容决定**：
   - 在 `app.py`/`agent` 发起流式响应前计算 `request_protected`：仅当本轮 `context.library`、授权检索结果 `sources`、或 `done` 最终 `sources` 中包含受保护 source（`is_platform_source`/受保护 hash）时才进入 current 全文缓冲路径；普通直答（auto-rag direct、无来源通用回答）不缓冲。
   - 对需要先检索再决定的 auto-rag：可在工具检索结果确定后标记 `stream_protected`，若包含受保护来源则后续正文缓冲；若第一轮已输出普通内容后触发 tool call，`resetAnswer` 仍可清空并进入缓冲，保证不泄漏；第一轮未检索前无受保护资料可泄漏（仅当初始 prompt/context 本身含受保护来源时需一开始就缓冲）。
   - 保留 `rag_scope_adapter.py` 对平台 quote 的删除/替换、`PROTECTED_VERBATIM_OUTPUT` 处理不变；仅让“是否丢弃中间帧”更精确。为该逻辑补测试：无受保护引用的普通直答必须收到多个增量 `content` 帧；含受保护来源的请求仍只在 done 前发合成 content/过滤 quote，且 split quote 不泄漏。
2. 去掉重复 projector/双重投影（至少缓存 `projector` 按请求作用域构建一次；`app.py` 或中间件统一投影），降低首字前 CPU 和延迟。
3. 可选兼容性：如果保留合成 content，至少让它带与普通流一致的 `format`/streamed 语义，且不要与 done.answer 触发前端双动画；但根治仍应恢复普通直答真实增量。

**前端（即使后端仍单条内容也不应二次重播）**
1. 在 `app.js:447-450` `await streamReveal.drain()` 后记录 reveal 已展示的最终文本/是否完整；若 reveal 已经显示了 `finalAnswer`（或 `streamReveal.text===finalAnswer`），强制 `skipTypewriter=true`，不要执行 `ai.text=''` + `typewriter.start`；仅当 `ai.text` 尚未展示过最终答案（例如 draft-done、无 reveal 文本）时才走 typewriter。
2. 在 `createStreamReveal.setTarget`（`chat-service.js:476-482`）区分“resetAnswer 清空”和“最终答案权威替换”：最终替换不要无条件 `shown=0` 重播；若已有可见前缀可保留，或直接 `snap()` 更新（`final:true && streamed:true` 已跳过 setTarget，需统一策略）。
3. 确保多个路径（`/api/ai/stream` 的 `verified_content`、strict `verified_answer_chunks` 单行、旧 learning/fallback、companion 指南 `content`+`done.reply`）不会产生“同一内容 content 一次 + done 一次再 typewriter”的双播；补前端单测覆盖 `contentUpdates=1`、无 format、`final:true` 已有 reveal 展示完成等场景。
4. 保留 `resetAnswer` 仅用于“已有草稿正文后模型决定调用 tool”的真正重置；不要把它当完成重播。

### 6.2 问题 1 修复（Top Anchoring + 停止强制跟底）

1. **主助手改为明确锚点状态机**（`app.js`）：
   - 不再在 `paintAi` 无条件 `scrollTop=scrollHeight`。用 `followMode`: 新回答开始时 `followMode='topAnchor'`，在更新前后记录回答气泡顶部相对 `#chatThread` 的位置；自动滚动最多将回答开头滚到容器顶部附近（例如 `threadRect.top + 12px`），到达后立即转为 `followMode='free'` 停止自动跟随，后续流式只做 `scrollTop` 补偿保持当前阅读位置。
   - 用户一旦 `wheel/touchmove/keydown/scroll` 主动上滚（无论滚动条/键盘），立即 `followMode='free'` 并保留阅读位置；去掉/修正 `isProgrammaticScroll` 吞第一个用户 scroll 的问题（记录目标 scrollTop 或使用 rAF 标志自动清除，不要直接丢弃 scroll 事件）。
   - 统一 `onScroll`、`render()` 和 `finally` 的阈值/状态，`render()` 不再仅凭 `nearBottom<90` 强制滚底；保留消息锚点（消息 id + 相对 offset）跨 `render()` 恢复；移除或严格限制 `window.scrollBy`。
   - 完成时 `render()` 仅在用户仍处于跟随状态且明确需要时定位；推荐问题返回后的 `render()` 保留当前滚动位置。
2. **小涯**（`study-companion.js`）：删除 `|| busy`，改为 `nearBottom && !userScrolledUp` 才滚底；增加跟底/用户上滚状态和滚轮/触摸/键盘监听；`drawMessages` 更新前保存消息锚点/scrollTop，替换后恢复；优先只更新最后一条流式消息节点而非全量 `list.innerHTML`。
3. DOM 更新：主助手流式增量更新正文尾部节点/按块更新而非每帧重写整个 `.rich-content.innerHTML`，保证（或手动维护）锚点稳定；配合顶部锚定后回答开头可稳定停留在可视区顶部，用户可从开头阅读。

### 6.3 最小改动排序建议

1. **先修后端受保护缓冲范围**（消除普通直答“只剩 done 单条 content”的根因，同时降低双重投影 CPU/首字延迟；必须保留真正受保护引用缓冲）。
2. **同时修前端 `streamReveal` 完成与 `typewriter` 的互斥**（防止任何单条 content/兼容路径再次双播；改 `app.js:487-493` 与 `streamReveal` 完成后判定）。
3. **再改滚动顶部锚定**（主助手 `paintAi`/`render`/`finally` 状态机 + 小涯 `drawMessages`）；这三处改动可小范围修改并分别补 mock 浏览器回归（无需真实 API 即可验证 10-chunk 流、受保护单条 content、上滚/键盘/滚动条场景）。

---

## 7. 本轮复现的限制与未修改声明

- 未修改任何正式实现代码、`docs` 以外配置或正式 `workspace.sqlite`；未 commit/push。
- 真实请求仅 2 条，运行在隔离 Temp 数据目录与本地 uvicorn 随机端口，未触碰正式服务/数据库；真实 API 上游延迟较高（直答约 7.6s 模型、资料检索约 17s），因此真实耗时包含网络波动，但 SSE 事件类型/单条合成 content/DOM 重播时间关系与 mock 完全一致。
- 浏览器复现基于 Chromium headless；真实用户浏览器若启用 `prefers-reduced-motion: reduce`，streamReveal/typewriter 会按代码即时显示，不会观察到慢/快双播，但根因仍存在（受保护单条 content + 原生 typewriter 逻辑）；键盘/滚动条/触摸上滚的 `isProgrammaticScroll` 场景为代码级判断，建议修复后用真实浏览器补测。
