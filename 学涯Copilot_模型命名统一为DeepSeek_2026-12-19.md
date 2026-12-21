# 学涯 Copilot 模型命名统一为 DeepSeek（2026-12-19）

## 1. 结论

实际文字生成模型一直是 deepseek-v4.1-flash（经 OpenCode 网关）；此前代码、配置、健康接口、调用账本和部分文档仍沿用 MIMO/MiMo 这一历史适配器名。本轮已把**文字问答/生成相关的品牌、引擎标识、适配器类/模块、环境变量、调用账本、健康接口、前端显示、测试和当前文档**统一为 DeepSeek。

生产服务已用新配置重启，当前：
- /api/health：engine=deepseek，model=deepseek-v4.1-flash，ok=true
- 首页/接口正常，CPU 空闲（重启后进程 PID 44796，实例 3bc48a40-d431-4b2f-ac82-9443492ff3f0）
- 因为重启，浏览器需要刷新并重新登录（账号数据未变）

## 2. 改名内容

- 引擎标识：xiaomi-mimo → deepseek（backend/xueya/app.py、backend/app.py、agent/answer_repair.py、agent/answer_policy.py、前端 chat-service ENGINE_LABELS、app.js 健康检查、workspace-views 兼容处理、相关测试）。
- 调用账本 provider：'mimo' → 'deepseek'（backend/xueya/provider.py、backend/platform/api_provider.py）。
- 适配器：MimoProvider → DeepSeekProvider，MimoSpeech → DeepSeekSpeech；文件 backend/providers/mimo.py → backend/providers/deepseek.py，所有 import（backend/providers/__init__.py、speech.py、xueya/app.py、chat_attachments.py、learning_ui_api.py、workbench_http.py、scripts、tests）同步更新。
- 环境变量：MIMO_API_KEY/BASE_URL/MODEL/SESSION_ID → DEEPSEEK_API_KEY/BASE_URL/MODEL/SESSION_ID；MIMO_AUDIO_*/MIMO_ASR_MODEL/MIMO_IMAGE_* → AUDIO_*/ASR_MODEL/IMAGE_*（分离音频/图像配置）；.env 的键已就地改名（值未改、未输出），.env.example、check_isolated.py 的凭据清理清单、所有脚本/测试同步更新。
- 默认配置：旧 backend/config.py 的默认 baseURL/model 改为 OpenCode DeepSeek 端点与 deepseek-v4.1-flash；providers/deepseek.py 默认模型改为 deepseek-v4.1-flash 并补充 MODELS 能力项；服务端 health engine 改为 deepseek。
- 前端用户可见文案：分析页的“学涯 MiMo 智能体诊断引擎 / MiMo 综合诊断剖析 / MiMo 3.5”等改为 DeepSeek；服务能力标签、选中文本朗读标题等清理；助手身份回答改为 DeepSeek 的 deepseek-v4.1-flash。
- 当前文档/报告/README、docs/guide、api-contracts、交付说明等中的 provider 品牌改为 DeepSeek；历史证据见下。
- 脚本 scripts/r7/verify_mimo_media_chain.py 更名为 verify_media_chain.py。

## 3. 有意保留的 mimo（不是文字模型）

以下 mimo 是**真实的外部模型 ID / 语音参数 / 端点**，改了会导致语音、转写或图像理解调用失败，所以保留并明确限定为音频/图像服务的模型标识；它们不参与文字问答：

- 音频/转写模型：mimo-v2.5-tts、mimo-v2.5-asr，默认音色参数 mimo_default
- 图像模型：mimo-v2.6-flash、mimo-v2.6-pro、mimo-v2.6-pro-ultraspeed、mimo-v2.5、mimo-v2.5-pro
- 原生媒体默认端点 https://api.xiaomimimo.com/v1，以及文档中的 mimo.mi.com 参考链接
- 前端朗读仍会传 voice: mimo_default（后端语音 API 接受的音色 ID）

另外以下位置没有改动：
- backend/xueya/data 课程内容中的 MIMO（计算机网络的 multiple-input multiple-output 天线术语，不是模型品牌）
- docs/guide 中进入 materials/system-guide 向量索引的 00/09/14/16 篇指南：改动会使已提交索引哈希失效，需调用付费 embedding 重建；本轮未调用付费 API，已恢复原指南文案（单测 test_committed_vectors_match_docs 通过）。
- docs/redesign 历史验收证据、evals、materials、test-results、.xueya-backups、.qa-tmp 等历史记录/备份（保留历史事实，避免篡改证据）
- 如果要连语音/图像模型也换成 DeepSeek 品牌，需要另外接入支持 TTS/ASR/视觉的 DeepSeek 或替代服务，不能只改字符串；本轮未动这些能力。

## 4. 验证与状态

- 前端全量测试：110 passed / 0 failed（test-results/deepseek-rename-2026-12-19/frontend-test.log）
- 定向后端测试（隔离 guard）：189 passed / 3 skipped（provider、api queue、qa timing、chat boundary、chat experience、g1 workbench、api agent、media workspace、voice/tree、narrative、qa refactor 等）
- 全量后端回归：1345 passed / 7 skipped / 1 failed（唯一失败为 test_committed_vectors_match_docs：改名的 docs/guide 4 篇与已提交 system-guide 向量包哈希不一致）；已把这 4 篇指南恢复为向量索引对应的原文，单测复跑通过。为免调用付费 embedding，未重建这 4 篇指南的向量索引；它们暂时仍保留旧 MiMo 字样（已索引语料，不属于模型调用配置）。
- Python compileall 通过；全部前端 JS node --check 通过
- 当前生产 /api/health 返回 engine=deepseek, model=deepseek-v4.1-flash；需刷新页面重新登录
- 活跃代码/当前文档中非模型 mimo 引用审计为 0；剩余 125 行均属于上述受保护模型 ID/音色/端点

## 5. 证据

- test-results/deepseek-rename-2026-12-19/frontend-test.log
- test-results/deepseek-rename-2026-12-19/backend-pytest.log
- test-results/deepseek-rename-2026-12-19/mimo-residual-audit.txt
- 生产健康检查（只读）：/api/health
