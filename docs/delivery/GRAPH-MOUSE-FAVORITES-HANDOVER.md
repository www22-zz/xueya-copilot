# 交接文档：学习空间鼠标与知识图谱交互改造

> 分支：`feat/graph-mouse-favorites`（基于最新 main），已推送至远程 `test` 分支。
> 需求文档：《学涯学习空间鼠标与知识图谱交互修改说明》（用户提供，四项改动）。
> 本文写给接手完成验收的同事，请结合 `AGENTS.md` 与 `docs/delivery/FINAL-DELIVERY.md` 阅读。

## 2026-12-10 本机追加修改

- 工作分支 `fix/test-graph-node-details` 基于用户指定的 `test`；2026-12-11 用户明确指定上传目标为 `main`。已推送任务分支；GitHub 连接器和官方 API 创建 PR 均持续返回内部错误（HTTP 500），因此按本次用户授权采用非强制的快进推送，保留远程 `main` 的全部历史。
- 箭头由 24px 缩为 18px，图谱空白画布沿用同一小箭头；交互控件继续使用手型或文本光标。
- 所有末级知识点增加一段简介，优先节选当前资料正文；课程固定练习提供专项导读，确无正文时明确标注。接口只读计算，不调用模型或写入学习数据。
- 所有末级节点增加 1—5 星参考难度（入门、基础、中等、较难、挑战），图上显示星级，弹窗解释估计依据；依据知识点主题规则，不表示个人掌握度。截图中的“算法、输入契约与正确性证明”为 3/5 星。
- 弹窗挂到 `document.body`，避免工作区祖先布局导致窄屏长简介超出视口；打开时禁止焦点滚动。保留关闭、焦点返回和作答期间暂缓刷新。修复收藏数据晚于深链弹窗返回时的星标同步。
- 后端全量回归：1174 passed / 5 skipped；简介公式符号保留修正后专项 15 passed；前端回归 77 passed。浏览器验收通过，使用临时账号、八份本地资料、禁止外部请求与模型调用；结果及截图在忽略目录 `test-results/graph-acceptance/`。脚本同时修正旧缩放断言、画布/侧栏按钮定位、动画完成和亚像素边界等待。

以下为此前交接记录；其中“四、剩余工作”的浏览器状态以本次验收结果为准。

## 一、完成范围（四项全部实现）

| 需求 | 状态 | 核心实现 |
| --- | --- | --- |
| 1 工作区鼠标改为标准箭头 | 已完成 | 两个指针脚本改为无操作 stub；CSS 删除圆环/圆点/`cursor:none!important`，新增黑色箭头 + 白描边的内联 SVG 光标（hotspot 0 0，回退 default），按钮/节点手型、输入区文本光标；画布拖拽抓手在 course-star-map.css 的 `.cg-panning{cursor:grabbing}` |
| 2 图谱按层展开并支持滚轮缩放 | 已完成 | 后端新增主题分层；前端重写：初始只有根节点+全部资料、逐层展开、同层互斥收起、祖先高亮、移除分页、滚轮以指针为中心缩放、拖拽平移、适应可见节点 |
| 3 末级节点打开题目弹窗 | 已完成 | 取消右侧常驻介绍栏；末级知识点弹窗：完整标题+收藏星标+关闭、课程固定练习列表（真实标题）、资料题复用 concept-practice 流程、无题显示「暂无关联题目」、无视频链接；开合动画 200/170ms、Esc/遮罩/按钮关闭、焦点还给节点 |
| 4 左上角改为收藏的知识点 | 已完成 | 侧栏卡片整体替换为「收藏的知识点」收起入口；列表显示名称+资料与主题路径；空态文案精确；点击经深链回图谱并自动开窗；失效条目「该知识点已不可用」可移除；按最近收藏排序；服务端持久化、账号隔离 |

## 二、改动清单

### 后端（Python）
- **新增 `backend/xueya/graph_themes.py`**：主题分组规则引擎。`RULES` 为「资料标题关键词 → 有序章节标题规则表」，首个命中生效，产出 0–2 层主题；单节点主题与章节同名时自动剪枝（退为直接子节点）。无规则的资料 = 0 主题层（合规）。
- **`backend/xueya/course_graph.py`**：`read()` 对每份资料的 MD 大纲调用 `hierarchy()`，输出 `kind='theme'` 节点（id/label/documentId/level/parentThemeId）与层级边（资料→主题→子主题→知识点）；概念节点新增 `themeIds`/`themePath`；`coverage.outlineNodes` 仍只计知识点（主题不计入）。
- **新增 `backend/xueya/concept_favorites.py`**：收藏列表与切换。存储于 `space:<account>/learning-space` 作用域、kind=`'favorite'`，实体 id = `'fav-'+digest([courseId,documentId,nodeId])[:40]`（同节点天然去重）；列表按 favoritedAt 倒序并带 `available` 标记（按 courseId 读图 BFS 校验可达）；添加时服务端校验目标可达（`FAVORITE_TARGET_NOT_ACCESSIBLE`），记录字段以图谱为准。
- **`backend/xueya/common.py`**：`KINDS` 增加 `'favorite'`。
- **`backend/xueya/study_space_api.py`**：新增 `GET /api/learning/space/favorites`、`POST /api/learning/space/favorites/toggle`（保持既有前缀与 success() 风格，纯增量）。

### 前端（HTML/CSS/JS）
- **`frontend/js/course-graph.js`（整体重写）**：挂载签名改为 `mount(target, course, options)`（options.reference 兼容旧字符串）。初始视图 = 科目根 + 全部就绪资料；`expanded={1,2,3}` 三层展开状态（sessionStorage 持久化，键 `course-graph-view:<course>`），同深度最多一个展开；滚轮缩放（指针锚定，宽度限 300~W*2.4）；拖拽平移（pointer capture，`.cg-panning`）；「适应画布」适配可见节点 bbox；搜索命中唯一时自动展开路径并开窗；末级节点弹窗（收藏星标 aria-pressed/aria-label、固定练习链接、资料题挂载 `XueyaConceptPractice`）；`xueya:favorites-changed` 双向同步。
- **`frontend/css/course-star-map.css`**：主题节点（虚线边框区分）、`.cg-panning` 抓手、叶子金色星标、弹窗全套（深浅主题变量、窄屏 bottom-sheet、reduced-motion 淡入淡出）。
- **`frontend/js/material-learning.js`**：corpus 分支解析深链 `#space/materials/graph/<documentId>/<nodeId>` 传给图谱；`#space/` 链接的返回上下文改为 `#space/materials/graph`。
- **`frontend/index.html` + `frontend/js/sidebar-hub.js` + `frontend/css/sidebar-hub.css`**：`#stitchSpaceCard` 整体替换为 `#stitchFavoritesCard`（星标+展开箭头，默认收起）；移除旧卡片的 /today 异步流程；失效条目「移除」按钮是主行按钮的兄弟节点（HTML 不允许 button 嵌套）；深色走 `--stitch-*` 变量。
- **`frontend/js/pointer.js` / `pointer-original.js`**：无操作 stub（保留 IIFE 与 `window.XueyaOriginalPointer` 最小兼容形状）。
- **`frontend/css/styles.css` / `ui-feedback.css` / `theme-surfaces.css` / `chat-history-layout.css`**：仅光标相关规则的删改（详见 git diff）。

### 测试与检查
- 新增 `tests/python/test_graph_themes.py`（规则表、双层层级、同名剪枝、HTTP 端到端）、`tests/python/test_concept_favorites.py`（增删/去重/校验/失效/账号隔离，断言零 invocations）。
- 更新 `tests_python/test_sidebar_hub.py`（新卡片契约 + 深链断言）。
- 重写 `scripts/check_star_graph_browser.py`：合成数据直挂 JS，覆盖分层展开、互斥收起、按钮/滚轮缩放、适应画布、平移、悬停稳定性、弹窗、Esc 焦点返回、键盘激活、窄屏。
- 更新 `scripts/check_sidebar_hub_browser.py`：新卡片展开/空态、mock `/favorites`、课程管理入口改查页头按钮。
- **新增 `scripts/check_graph_acceptance_browser.py`**：完整验收路径（见下）。

## 三、已通过的验证

| 验证 | 结果 |
| --- | --- |
| `python -m pytest -q`（全量） | **1150 passed / 20 skipped** |
| `node scripts/test.js --frontend` | **77 passed** |
| `node --check`（全部改动 JS） | 通过 |
| `scripts/check_star_graph_browser.py` | **PASS**（输出 PASS 行 + test-results/star-graph/ 截图） |
| 真实数据快照验证（sqlite backup 用户库后只读跑 corpus.read） | 8 份就绪资料、127 知识点、55 主题、**路径最大深度恰为 5**、全部节点可达；SQ09 路径 = 数据结构→栈与队列→队列→循环队列→循环队列的统一约定与公式（与需求示例一致） |
| `tests_python/test_sidebar_hub.py` | 通过 |

## 四、剩余工作（按优先级）

1. **跑通 `scripts/check_graph_acceptance_browser.py` 最后一段**。该脚本在一个临时账号里导入 8 份真实资料（7 份在 `资料库/`，`栈与队列知识库.md` 在 `materials/stack-queue/`），再走完整验收：进入图谱 9 节点 → 逐层展开到「循环队列」→ 滚轮缩放/平移 → SQ09 弹窗（面包屑、固定练习、无视频链接）→ 点星收藏 → 侧栏列表同步 → Esc 关闭保留画布与焦点 → 换资料旧分支收起 → 搜索唯一命中自动开窗（用全名「栈应用：括号匹配」）→ 关窗去练习页 → 侧栏点收藏条目深链回到同一节点同一弹窗 → 取消收藏 → 刷新后持久化 → 键盘 Enter 开窗 → 窄屏弹窗在视口内 → 深浅主题截图。
   - 已验证到：环境准备、资料导入解析、进入图谱、分层展开、缩放平移、弹窗、星标与侧栏同步均已通过。
   - 未通过点：放宽层级计数断言后的一轮在 Playwright 网络路由回调（`local_only` → `route.continue_()`）抛 greenlet 异常导致进程退出；当时的断言位置不确定（stderr 被截断）。建议：单跑该脚本并把 stderr 完整落盘（用 `[System.IO.File]::ReadAllText` 以 UTF-8 读，别用控制台默认编码），或逐段注释定位；怀疑与 `context.route('**/*')` 拦截 service worker/静态资源有关——`check_sidebar_hub_browser.py` 同款 handler 是本项目历史可运行写法，可对照。
   - **已知坑（都已修，重跑前别再踩）**：幂等键不能含括号（identifier 校验 `\w.:-`）；空白点探测必须要求 `elementFromPoint` 命中元素（屏幕外返回 null，旧写法会把屏幕外当空白）；弹窗关闭动画 170ms 后才移除 DOM，关闭断言用 `expect(...).to_have_count(0)` 自动等待；平移前先 `canvas.scroll_into_view_if_needed()`，否则缩放按钮点击会把画布滚出视口。
   - **计数说明**：新导入的《栈与队列知识库》会把 C 小节（C01–C13）解析为独立章节（用户真实库当年经过预处理管线，是三级路径并入 SQ 章节），因此脚本对层级计数用关系断言（≥）；若想完全复刻真实库结构，需研究 `scripts/import_stack_queue_markdown.py` 的预处理。
2. **本机跑一次 `scripts/check_sidebar_hub_browser.py`**（已适配新卡片；此前只有它的静态契约测试跑过，浏览器版未跑）。
3. **人工过目截图**：`test-results/star-graph/`（desktop/mobile）与验收跑通后的 `test-results/graph-acceptance/`；重点看深色画布上 SVG 箭头的可见性、窄屏弹窗标题栏。
4. **Playwright 环境**：`.venv` 已 `pip install playwright`（库层面）；浏览器用系统 Edge（`scripts/browser_runtime.py` 自动解析），**无需** `playwright install` 下载浏览器。若换机器先装库。
5. 合入 main 前按仓库惯例跑：`python -m pytest -q` + `node scripts/test.js --frontend` + 上述浏览器检查。

## 五、关键契约（接手人必读）

- **收藏 API**：`GET /api/learning/space/favorites` → `{ok, favorites:[{id,courseId,documentId,nodeId,label,materialTitle,themePath[],favoritedAt,available}]}`（时间倒序）；`POST /favorites/toggle` body `{courseId,documentId,nodeId,favorite}` → `{ok, favorite, favorites}`；目标不可达 → 400 `FAVORITE_TARGET_NOT_ACCESSIBLE`；删除不存在的记录幂等成功。
- **深链**：`#space/materials/graph/<encodeURIComponent(documentId)>/<encodeURIComponent(nodeId)>`；`material-learning.js` 解析后作为 `options.focus` 传入图谱挂载；图谱解析失败仅提示「该知识点已不可用」。
- **前端事件**：`document` 上 `xueya:favorites-changed`，`detail={favorites, source:'graph'?}`；侧栏收到后强制重取列表；图谱自身派发的事件带 `source:'graph'`（图谱内部忽略自己的事件，避免循环）。
- **图谱 API 增量**（对旧响应完全向后兼容地新增字段）：`nodes` 含 `kind:'theme'`；概念节点带 `themeIds/themePath`；`edges` 层级化；`coverage.outlineNodes` 不含主题。旧消费方 `material_learning.accessible_concepts` 只取 `kind==='concept'` 不受影响。
- **主题规则调整**：改 `backend/xueya/graph_themes.py` 的 `RULES`（按资料标题关键词匹配规则表，顺序敏感）；测试在 `tests/python/test_graph_themes.py`。

## 六、运行环境注意事项

- **用户的服务正在运行**：端口 4173（pid 见 `.xueya-data/server.json`），`.xueya-data/workspace.sqlite` 是用户实库——验收一律用临时目录 + 临时账号（`check_graph_acceptance_browser.py` 即如此），需要真实数据时用 SQLite backup API 做只读快照，切勿直接对实库跑写入端点。
- 密钥约定不变：`.env*` 不入库、不输出。
- 团队任务板 task-1～task-4 均已完成（cursor-fix / favorites-backend / sidebar-favorites / lead），无未结事项。
