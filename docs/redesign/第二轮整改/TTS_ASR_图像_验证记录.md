# TTS / ASR / 图像理解真实链路验证记录（R4 · task-26）

日期：2026-12-13 21:21–21:22（Asia/Shanghai）
分支：remediation/r1-r6-20261213（未 commit、未切分支、未 push）
范围：真实 MiMo 音频/图像能力验证（MiMo 原账号已充值）；只改本任务写作用域（`scripts/r7/`、`.tmp/media-verify/`、本文件、`R4_证据/media/`）；
**未修改** backend/**、frontend/**、.env、其他 Agent 证据；未调用 /ai-score；未 git commit。

## 1. 结论摘要

| 能力 | 结果 | 模型（真实出站） | 证据 |
|---|---|---|---|
| TTS | ✅ 3/3 音色 HTTP 200，返回 `data:audio/wav;base64,...`，WAV 头与时长合法 | `mimo-v2.5-tts`（MiMo） | 3 个 WAV 字节 192044–215084，24kHz/单声道/16bit，4.0–4.48s |
| ASR | ✅ 上传 TTS WAV → `media/transcribe` HTTP 200，识别文本与 TTS 原文**逐字一致** | `mimo-v2.5-asr`（MiMo） | 21 字全部命中，账本 `seconds: 5` |
| 图像理解 | ✅ 合成小图 → `media/recognize` HTTP 200，返回 observations/uncertainties/recognizedProblem；`media/confirm` 复核通过 | `mimo-v2.6-flash`（MiMo） | 4 条观察、2 条不确定、题干识别为 `3 + 4 = ?`，revision 1 → confirm revision 2（`confirmed`） |
| 文本模型 | ✅ 未回退 MiMo：config 与实际出站均为 OpenCode Go `deepseek-v4.1-flash` | `deepseek-v4.1-flash`（OpenCode Go） | 出站 `POST https://opencode.ai/inference/go/openai/v1/chat/completions` 200，账本 `billing_source: go` |

自动检查：**36 项检查，passed=true，0 项失败**；其中 2 项 advisory（不阻塞）：
`text_generation_content_returned`（文本探针被 16 token 上限截断，见第 6 节）、`text_invocation_status_succeeded`（同因，账本如实记为 failed 并保留 usage）。

成本：本次真实调用上限为 **TTS 3 次 + ASR 1 次 + 图像 1 次 + 文本 1 次**，全部为短文本/短音频/合成小图；
OpenCode 侧 usage 记录 `list_cost=1.59e-05`（文本探针），MiMo 侧 usage 为 token/秒数、**未返回账单金额**，故总成本记为 unknown；未对任何失败调用做自动付费重试。

## 2. 隔离环境与鉴权路径

- 数据目录：`.tmp/media-verify/20261213-212126/data`（临时 SQLite + 文件库），通过 `dataclasses.replace(load_config(), data_dir=...)` 覆写，**未触碰 .xueya-data / .env**；验证前后 `.env` sha256 均为 `0d5f1737…a2ba43`（一致）。
- 应用：真实 `create_app(load_config())`（provider 为真实 `MimoProvider`，带只读记录型 transport），`TestClient(base_url=http://127.0.0.1)`；`start_jobs=False`（本链路全部为同步接口，不启动后台作业）。
- 鉴权：隔离账号注册（`POST /api/account/register`，HTTP 200）→ 账号 cookie；`X-Xueya-Token` 取自 `app.state.token`（生产 `XUEYA_REQUIRE_LOCAL_TOKEN=1`，`/api/tts` 的 loopback + token 双校验真实生效）。
- 能力探测：`GET /api/learning/workspace` 200（`capabilities.model=true, speech=true`）；
  `GET /api/learning/media-workspace/workspace` 200，`capabilities={asr:true, tts:true, image:true}`，voices 为 9 个音色全集。

## 3. TTS 实测（`POST /api/tts`）

文本：`三角形有三条边，三个内角的和是一百八十度。`

| 音色 | HTTP | ok | 响应 model | WAV 字节 | 时长 | 采样率/声道/位深 | 响应耗时 | 响应体大小 |
|---|---|---|---|---|---|---|---|---|
| `mimo_default` | 200 | true | `mimo-v2.5-tts` | 215084 | 4480 ms | 24000 Hz / 1 / 16 bit | 4506 ms | 286853 B |
| `冰糖` | 200 | true | `mimo-v2.5-tts` | 199724 | 4160 ms | 24000 Hz / 1 / 16 bit | 5649 ms | 266373 B |
| `苏打` | 200 | true | `mimo-v2.5-tts` | 192044 | 4000 ms | 24000 Hz / 1 / 16 bit | 9621 ms | 256133 B |

- 返回字段 `audio` 前缀为 `data:audio/wav;base64,`（长度 256060–286780 字符，未在证据中写入音频 base64 或密钥）。
- WAV 44 字节头解析示例（mimo_default）：`RIFF` / `wave` / `fmt`(`audioFormat=1`, `channels=1`, `sampleRate=24000`, `bitsPerSample=16`) / `data`(`dataSize=215040`)；与 `wav_info()` 采样数换算一致。
- WAV 保存位置（临时）：`.tmp/media-verify/20261213-212126/tts/tts-{mimo_default,冰糖,苏打}.wav`；sha256 前 32 位 `afe4814c…` / `bf72770b…` / `f450d86f…`。
- 出站记录：3 次均为 `POST https://api.xiaomimimo.com/v1/chat/completions`，body `model=mimo-v2.5-tts`、`audio.format=wav`、`audio.voice=<音色>`，HTTP 200。

## 4. ASR 实测（TTS WAV → `media/upload` → `media/transcribe`）

1. 上传：`POST /api/learning/media/upload?name=tts-mimo_default.wav&durationMs=4480`（`Content-Type: audio/wav`）→ HTTP 200，media `id=4642d976…`, `version=1`, `kind=audio`, `mime=audio/wav`, `startMs=0`, `endMs=4480`, `durationMs=4480`。
2. 转写：`POST /api/learning/media/transcribe`，segment `{id, version:"1", startMs:0, endMs:4480}` → HTTP 200，耗时 2133 ms。
3. 识别结果（`result.text`，21 字）：

> 三角形有三条边，三个内角的和是一百八十度。

  与 TTS 原文逐字一致（标点一致）→ 自动检查 `asr_text_roundtrip_matches_tts=true`；segment `timestampPrecision=segment`；整体 `status=transcribed-needs-review`（需人工核对，符合接口契约）。
4. 出站记录：1 次 `POST https://api.xiaomimimo.com/v1/chat/completions`，body `model=mimo-v2.5-asr`、`asr_options={language:auto}`、`input_audio`（data URL），HTTP 200。
5. 账本 usage：`prompt_tokens=50, completion_tokens=22, audio_tokens=29, seconds=5`。

## 5. 图像理解实测（`media/recognize` + `media/confirm`）

- 输入图：`scripts/r7/make_verify_image.py` 用 Pillow 合成的白底黑字小图 `3 + 4 = ?`（380×150 PNG，3474 B，sha256 `b2531232…`），
  保存于 `.tmp/media-verify/inputs/arithmetic.png`（非真实用户资料，避免隐私问题）。
- 上传：`POST /api/learning/media/upload?name=arithmetic.png`（`Content-Type: image/png`）→ HTTP 200，media `id=bcfacee0…`, `version=1`, `kind=image`。
- 识别：`POST /api/learning/media/recognize` `{id, version:"1", question:"…只描述可见内容…"}` → HTTP 200，耗时 11630 ms，返回 artifact `revision=1`，`content.model=mimo-v2.6-flash`，`status=awaiting_user`、`requiresRecognitionConfirmation=true`。
  - observations（4 条）：白底黑字居中一行数学式子 `3 + 4 = ?`；逐字符为 3、+、4、=、?；常规无衬线体、无手写痕迹；画面无其他元素。
  - uncertainties（2 条）：未标明作答区域，无法确认学生是否已作答；无法判断是印刷题面还是学生抄写（倾向印刷，已明确标注为推断）。
  - recognizedProblem：`识别题干与作答：题干为'3 + 4 = ?'，学生作答情况在本图中不可见，未作识别与评分。`（明确区分"可见/不可见/推断"，未替学生打分，符合 `media_service.image_question` 系统约束）。
- 复核：`POST /api/learning/media/confirm` `{id, expectedRevision:1, confirmed:true, correctedProblem:…}` → HTTP 200，`revision=2`、`status=confirmed`。
- 出站记录：1 次 `POST https://api.xiaomimimo.com/v1/chat/completions`，body `model=mimo-v2.6-flash` + `image_url`(data URL)，HTTP 200；
  账本 usage：`prompt_tokens=169, completion_tokens=280, image_tokens=60`。

## 6. 文本模型未回退确认（MiMo 只用于 TTS/ASR/图像）

- 配置：`config.model=deepseek-v4.1-flash`，`config.base_url=https://opencode.ai/inference/go/openai/v1`（host=opencode.ai）；
  `config.audio_base_url=config.image_base_url=https://api.xiaomimimo.com/v1`（音频/图像独立 provider），
  `audio_model=mimo-v2.5-tts`、`asr_model=mimo-v2.5-asr`、`image_model=mimo-v2.6-flash`，三处 API key 均存在。
- `GET /api/health` 返回 `model=deepseek-v4.1-flash`（engine 字段沿用历史名 `xiaomi-mimo`，仅展示用，不代表文本路由）。
- 真实出站比对（记录型 transport，只记 URL/model/状态，不记密钥）：
  - 文本探针 → `POST https://opencode.ai/inference/go/openai/v1/chat/completions`，`model=deepseek-v4.1-flash`，HTTP 200，耗时 1590 ms；
  - TTS/ASR/图像 5 次 → 全部 `api.xiaomimimo.com`；文本端点无 MiMo 音频/图像模型，MiMo 端点无 deepseek 文本模型（自动检查均已通过）。
- 账本：文本调用 capability=text、`model=deepseek-v4.1-flash`、`usage.opencode.billing_source=go`（OpenCode Go 渠道），`list_cost=1.59e-05`。
- **advisory（如实记录，不重试）**：文本探针为控制成本设为 `max_output_tokens=16`，该模型 16 个 completion token 全部用于 reasoning（`reasoning_tokens=16`），`finish_reason=length` → 接口按既有策略返回 `AI_TRUNCATED`，故未取到生成文本内容；调用本身 HTTP 200、usage/计费渠道齐全，文本路由证据充分。
  按"真实付费 API 不自动付费重试"约定**未**自动二次调用；脚本已改为默认 `--text-max-tokens 256` 且 `thinking=disabled`，重跑可在不增加媒体调用的情况下取到文本内容（或单独重跑本项）。

## 7. 出站请求证据（本次全部 6 次真实外部调用）

| # | host | path | model | 模态 | HTTP | 耗时 |
|---|---|---|---|---|---|---|
| 1 | api.xiaomimimo.com | /v1/chat/completions | mimo-v2.5-tts | audio-out:wav:mimo_default | 200 | 4070 ms |
| 2 | api.xiaomimimo.com | /v1/chat/completions | mimo-v2.5-tts | audio-out:wav:冰糖 | 200 | 5253 ms |
| 3 | api.xiaomimimo.com | /v1/chat/completions | mimo-v2.5-tts | audio-out:wav:苏打 | 200 | 8824 ms |
| 4 | api.xiaomimimo.com | /v1/chat/completions | mimo-v2.5-asr | asr-options + input_audio | 200 | 2117 ms |
| 5 | api.xiaomimimo.com | /v1/chat/completions | mimo-v2.6-flash | image_url | 200 | 8757 ms |
| 6 | opencode.ai | /inference/go/openai/v1/chat/completions | deepseek-v4.1-flash | 文本 | 200 | 1590 ms |

## 8. 模型账本（复用主平台 invocations）

| capability | model | status | usage 摘要 |
|---|---|---|---|
| tts ×3 | mimo-v2.5-tts | succeeded | prompt/completion 138–168 / 27–30，cached 121–151 |
| asr ×1 | mimo-v2.5-asr | succeeded | prompt 50 / completion 22 / audio_tokens 29 / seconds 5 |
| image ×1 | mimo-v2.6-flash | succeeded | prompt 169 / completion 280 / image_tokens 60 |
| text ×1 | deepseek-v4.1-flash | failed（AI_TRUNCATED，advisory） | prompt 42 / completion 16（reasoning 16）/ opencode.go, list_cost 1.59e-05 |

账本（billingStatus）：MiMo 五次调用为 `not_reported`（供应商未回金额），文本为 `reported`（OpenCode usage 含计费字段）。

## 9. 未完成 / 限制 / 阻塞

- **无阻塞**：TTS、ASR、图像理解三条 MiMo 真实链路均验证通过；文本模型未回退。
- 文本探针未取到生成内容（仅 16 token 上限所致，见第 6 节 advisory）；未自动付费重试，留给 lead 决定是否补一次 256-token 探针（成本 <¥0.0001 量级）。
- ASR 只测了 1 条 4.48 s 的合成 TTS 语音（普通话、清晰）；未测长音频、方言、噪声、多人对话、`media/video` 视频采样链路（本任务卡未要求）。
- 图像只测了 1 张合成算术小图；未测真实拍照题、多题一图、手写体、PDF 页面渲染图。
- 未调用 `/api/ai`（完整 Agent 流程，费用/耗时不可控）与 `/ai-score`（任务卡禁止）；文本确认用 1 次 provider 级最小调用 + 出站记录 + 账本完成。
- 成本未知：MiMo 未回金额，OpenCode list_cost 为 1.59e-05（文本 1 次）；未从控制台核对账单。
- 旧 MiMo 密钥/账号仍由本机 `.env` 的 `MIMO_AUDIO_*`（文本模型不影响）；本次未修改任何环境变量，`.env` sha256 前后一致。

## 10. 复现与证据文件

- 复现（真实付费，短调用）：
  ``.venv\Scripts\python.exe scripts\r7\verify_mimo_media_chain.py``
- 仅按已有原始结果重算检查（**0 付费调用**）：
  ``.venv\Scripts\python.exe scripts\r7\verify_mimo_media_chain.py --recompute .tmp\media-verify\20261213-212126``
- 输入图生成：`<DSH bundled python> scripts\r7\make_verify_image.py`（Pillow 在 DSH 运行时，不在 .venv）。
- 证据 JSON：`docs/redesign/第二轮整改/R4_证据/media/mimo-media-verification-20261213-212126.json`（含 36 项检查、请求记录、账本、usage；无密钥/无完整音频 base64）。
- 原始结果与 WAV：`.tmp/media-verify/20261213-212126/`（results.json + tts/*.wav）；输入图：`.tmp/media-verify/inputs/arithmetic.png`。
- 新增脚本：`scripts/r7/verify_mimo_media_chain.py`（500 行左右，含 RecordingTransport 与 evaluate/recompute）、`scripts/r7/make_verify_image.py`。
- 未改动既有测试；未改 backend/frontend/.env/.tmp/delivery/其他 Agent 文件。可用 `git status` 复核本任务仅新增上述文件。
