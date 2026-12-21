# 学涯 Copilot · 408 真题库交接文档

最后更新：2026-12-14  
适用分支：feat/real-exam-408  
仓库：https://github.com/www22-zz/xueya-copilot

> 重要：代码在 Git，真实真题数据在私人数据包。只 clone 仓库不会得到真题正文、答案、图片和交付数据库；数据包只能私下转交，不得上传公开仓库、公开网盘或公开部署。

## 1. 交接物

| 内容 | 位置 | 是否进 Git |
|---|---|---|
| 代码、导入工具、测试、文档 | GitHub 分支 feat/real-exam-408 | 是 |
| 真实真题 SQLite、177 张图形资源、2026 解析全文、R8 截图 | 私人数据包 xueya_real_exam_20261214.zip | 否 |
| .env、API Key、私有账号 | 各自本机 | 否 |
| 正式服务 4173、正式数据库 | 不动 | 不适用 |

交接 ZIP：C:\Users\12638\Downloads\xueya_real_exam_20261214.zip  
解压目录：C:\Users\12638\Downloads\xueya_real_exam_20261214\

数据包内容：

- workspace-real-exam.sqlite：846 道真题、18 套模板、课程题库、408 原创题、五套精选卷
- assets/：177 张本地图形资源
- tools/：真题导入、2026 解析、完整性审计、考纲构建脚本
- data/：来源登记、2027 考纲映射
- evidence/：R8 验收截图和 JSON
- README.md、SHA256SUMS.txt、env.example

## 2. 新设备环境

要求：Windows、Python 3.11+（当前验证 3.13.9）；Node.js 20+ 只在构建前端或跑 Node 测试时需要，服务本身不需要。无 GPU/本地模型。

~~~powershell
git clone https://github.com/www22-zz/xueya-copilot.git
cd xueya-copilot
git checkout feat/real-exam-408
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.lock
~~~

## 3. 恢复真实题库

1. 解压私人数据包。
2. 复制数据库：

~~~powershell
New-Item -ItemType Directory -Force .tmp\delivery\db
Copy-Item C:\Users\<用户>\Downloads\xueya_real_exam_20261214\workspace-real-exam.sqlite .tmp\delivery\db\workspace.sqlite
~~~

3. 复制图形资源：

~~~powershell
Copy-Item C:\Users\<用户>\Downloads\xueya_real_exam_20261214\assets\past*.png frontend\assets\ -Force
~~~

4. 校验：

~~~powershell
.venv\Scripts\python.exe -m scripts.audit_real_exam_content
~~~

应看到 846 道、missingAssets=0、duplicateOptions=0、18 套 47 题/150 分。

## 4. 本机配置

~~~powershell
Copy-Item .env.example .env
~~~

至少在 .env 设置自己的 DEEPSEEK_API_KEY；不配置模型时，课程、真题练习、整卷考试和客观题报告仍可用；AI 助手、AI 参考评分、实时命题需要模型密钥。.env 永远不提交。

隔离服务启动：

~~~powershell
$env:TEMP="$PWD\.tmp\pytest-temp-v2"; $env:TMP=$env:TEMP
$env:XUEYA_DATA_DIR="$PWD\.tmp\delivery\db"
$env:PORT="4198"
$env:XUEYA_CATALOG_ENABLED="1"
$env:XUEYA_AUTO_IMPORT_STACK="0"
$env:XUEYA_AUTO_IMPORT_CORPUS="0"
$env:XUEYA_AUTO_IMPORT_DEMO="0"
.venv\Scripts\python.exe -m backend.xueya.server
~~~

访问：http://127.0.0.1:4198/#space/exam408/years  
账号见私人数据包 README；正式开发请建自己的本地账号。

## 5. 数据与 Git 边界

禁止提交：

- frontend/assets/past*.png（真题图形）
- .tmp/（数据库、临时数据、证据）
- docs/redesign/第二轮整改/R8_证据/（真题截图）
- .env、.env.team-embedding
- 私有数据库、AI 调用缓存、日志

.gitignore 已覆盖。提交前检查：

~~~powershell
git status --short
git ls-files | Select-String 'frontend/assets/past|workspace-real-exam|R8_证据|\.env$'
~~~

发现真实题面/答案/图片被 add：先 git reset，确认 .gitignore，不要 push。

## 6. 开发流程与测试

~~~powershell
git checkout -b feat/your-change
python -m pytest -q
npm run test:frontend
python scripts/r7_acceptance.py
python scripts/r8_real_exam_acceptance.py
~~~

最近记录：Python 1271 passed/6 skipped；R7 37/37；R8 20/20；前端 77 passed/0 failed。浏览器验收使用隔离 4198，不指向正式 4173。

## 7. 已知限制

1. 2026 五题待复核：past-2026-06/11/12/20/28，官方答案键与教材/题面口径冲突，题内已标【待复核】，不得称为已审核解析。
2. 2027 考纲 116 个章节/小节均有来源映射：37 项叶级，79 项章级回退；JSON 标 mappingLevel=chapter，不冒充叶级精确映射。
3. 2017 第 8 题、2009/2010 图形选项已从公开 Typst 源恢复。
4. 2026 首次独立解不一致 18 题：13 题复核为模型初解错误，5 题如上待复核。
5. 综合题默认待评；AI 参考评分不是官方阅卷。

## 8. 恢复后验收

- /api/health 返回 200
- 历年真题首页显示 18 年
- 2009/2010/2017 图形选项可见
- 2026 年 47 题、公式/代码无 Typst 原始命令
- 任一整套可开考、保存、刷新续考、交卷、报告
- 知识星轨考纲范围能变暗范围外节点
- 课程书架 8 门封面、视频、题库正常
- 私人数据包未进入 Git，.env 未提交

## 9. 故障排查

| 现象 | 检查 |
|---|---|
| 题库为空 | XUEYA_DATA_DIR 是否指向 .tmp/delivery/db；数据库名是否 workspace.sqlite |
| 图片空白 | assets/past*.png 是否复制；audit missingAssets |
| AI 报错 | 本机 .env key；题库功能仍应可用 |
| 端口占用 | 换 PORT=4199，不杀正式 4173 |
| 临时目录权限 | 用文档中的 $env:TEMP 指向工作区可写目录 |
| 测试失败 | 记录环境/日期/编译器，不为全绿弱化断言 |

## 10. 停止与备份

~~~powershell
Copy-Item .tmp\delivery\db\workspace.sqlite .tmp\delivery\db\workspace-backup-$(Get-Date -Format yyyyMMdd-HHmmss).sqlite
~~~

交接原则：公开仓库放代码；真实资料走私人数据包；待复核内容不冒充已审核；测试不弱化。
