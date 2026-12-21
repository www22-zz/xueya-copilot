r"""真实 DeepSeek TTS / ASR / 图像理解链路验证（任务卡 task-26）。

做法（与任务卡一致）：
1. load_config() 覆盖 data_dir 到 .tmp/media-verify/<run>/data，真实 create_app + TestClient；
2. 注册隔离账号，取 X-Xueya-Token，真实调用 POST /api/tts（多音色、短句）；
3. 把 TTS 返回的 WAV 走 /api/learning/media/upload + /api/learning/media/transcribe；
4. 上传合成小图走 /api/learning/media/recognize（含 media/confirm 复核）；
5. 直接调用 app.state.provider.generate 做一次极小的文本生成，并比对实际出站 URL/模型；
6. 输出 .tmp 与 docs/redesign/第二轮整改/R4_证据/media/ 证据 JSON。

约束：只读真实 API（不重试、不自动升级付费）；不修改 .env/backend/frontend；
证据中不写入 API Key、Authorization、完整音频 base64。

运行：
  .venv\Scripts\python.exe scripts\r7\verify_deepseek_media_chain.py
只根据已有原始结果重算检查项（不发起任何调用）：
  .venv\Scripts\python.exe scripts\r7\verify_deepseek_media_chain.py --recompute .tmp/media-verify/<run>
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import re
import struct
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx
from fastapi.testclient import TestClient

from backend.agent.media_audio import wav_info
from backend.providers.deepseek import MODELS
from backend.xueya.account_scope import account_owner, bind_owner
from backend.xueya.app import create_app
from backend.xueya.config import load_config
from backend.xueya.provider import DeepSeekProvider

TTS_TEXT = "三角形有三条边，三个内角的和是一百八十度。"
TTS_VOICES = ("mimo_default", "冰糖", "苏打")
TEXT_MODEL = "deepseek-v4.1-flash"
ACCOUNT_PASSWORD = "Verify12345"
IMAGE_QUESTION = "这是学习验证用的小图。请列出你看到的文字/图形，并给出识别到的题干；只描述可见内容，不要替学生作答。"


def sha256_file(path):
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def host_of(url):
    if not isinstance(url, str) or not url:
        return ""
    return (urlsplit(url).hostname or "").lower()


def wav_header(raw):
    try:
        (riff, chunk_size, wave_tag, fmt, fmt_size, audio_format, channels, rate,
         byte_rate, block_align, bits, data_tag, data_size) = struct.unpack("<4sI4s4sIHHIIHH4sI", raw[:44])
        return {"riff": riff.decode("latin1"), "chunkSize": chunk_size, "wave": wave_tag.decode("latin1"),
                "fmt": fmt.decode("latin1"), "fmtSize": fmt_size, "audioFormat": audio_format,
                "channels": channels, "sampleRate": rate, "byteRate": byte_rate, "blockAlign": block_align,
                "bitsPerSample": bits, "dataTag": data_tag.decode("latin1"), "dataSize": data_size}
    except struct.error:
        return {"headHex": raw[:16].hex()}


def normalize_text(value):
    return re.sub(r"[\s，。！？、,.!?;；:：'\"“”‘’（）()]", "", value or "")


def slug(value):
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(value))[:40]


def rel(path):
    try:
        return str(Path(path).resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


class RecordingTransport(httpx.AsyncBaseTransport):
    """记录出站请求的 host/path/model/模态与 HTTP 状态，不记录密钥和请求体内容。"""

    def __init__(self):
        self.records = []
        self._inner = None

    async def handle_async_request(self, request):
        if self._inner is None:
            self._inner = httpx.AsyncHTTPTransport()
        started = time.monotonic()
        entry = {"method": request.method, "scheme": request.url.scheme, "host": request.url.host,
                 "path": request.url.path, "model": None, "parts": [], "status": None, "elapsedMs": None}
        try:
            body = json.loads(request.content.decode("utf-8")) if request.content else {}
            entry["model"] = body.get("model")
            audio = body.get("audio") or {}
            if audio:
                entry["parts"].append("audio-out:%s:%s" % (audio.get("format"), audio.get("voice")))
            if body.get("asr_options"):
                entry["parts"].append("asr-options")
            if body.get("stream"):
                entry["parts"].append("stream")
            for message in body.get("messages") or []:
                content = message.get("content")
                if isinstance(content, list):
                    for part in content:
                        if isinstance(part, dict) and part.get("type") in ("image_url", "input_audio"):
                            entry["parts"].append(part["type"])
        except (ValueError, AttributeError, TypeError):
            pass
        try:
            response = await self._inner.handle_async_request(request)
            entry["status"] = response.status_code
            return response
        finally:
            entry["elapsedMs"] = round((time.monotonic() - started) * 1000)
            self.records.append(entry)

    async def aclose(self):
        if self._inner is not None:
            await self._inner.aclose()
            self._inner = None


def evaluate(results):
    """只依据 results 中的原始记录重算检查项，便于在不重复付费的前提下复核证据。"""
    checks = []

    def check(name, ok, detail=None, advisory=False):
        checks.append({"name": name, "ok": bool(ok), "advisory": bool(advisory),
                       "detail": "" if detail is None else str(detail)[:500]})
        return bool(ok)

    cfg = results.get("configuration") or {}
    tts = results.get("tts") or []
    asr = results.get("asr") or {}
    image = results.get("image") or {}
    text = results.get("text") or {}
    calls = results.get("recordedRequests") or []
    invocations = results.get("invocations") or []
    tts_text = results.get("ttsText") or TTS_TEXT

    check("text_model_is_deepseek_v4.1-flash", cfg.get("textModel") == TEXT_MODEL, cfg.get("textModel"))
    check("text_base_url_is_opencode", "opencode.ai" in host_of(cfg.get("textBaseUrl")), host_of(cfg.get("textBaseUrl")))
    check("audio_base_url_is_deepseek", host_of(cfg.get("audioBaseUrl")) == "api.xiaomimimo.com",
          host_of(cfg.get("audioBaseUrl")))
    check("audio_model_is_mimo-v2.5-tts", cfg.get("audioModel") == "mimo-v2.5-tts", cfg.get("audioModel"))
    check("asr_model_is_mimo-v2.5-asr", cfg.get("asrModel") == "mimo-v2.5-asr", cfg.get("asrModel"))
    check("image_model_is_mimo-v2.6-flash", cfg.get("imageModel") == "mimo-v2.6-flash", cfg.get("imageModel"))
    check("image_model_has_image_capability", MODELS.get(cfg.get("imageModel"), {}).get("image") is True,
          MODELS.get(cfg.get("imageModel"), {}))
    check("audio_and_image_credentials_present", bool(cfg.get("audioKeyPresent")) and bool(cfg.get("imageKeyPresent")),
          {"audio": cfg.get("audioKeyPresent"), "image": cfg.get("imageKeyPresent")})
    check("audio_base_url_not_text_base_url",
          host_of(cfg.get("audioBaseUrl")) != host_of(cfg.get("textBaseUrl")), None)
    check("audio_image_base_urls_are_deepseek", host_of(cfg.get("imageBaseUrl")) == "api.xiaomimimo.com",
          host_of(cfg.get("imageBaseUrl")))

    account = results.get("account") or {}
    check("isolated_account_registered", account.get("status") == 200 and bool(account.get("ok")), account)
    workspace = results.get("workspace") or {}
    check("learning_workspace_ready", workspace.get("status") == 200 and bool(workspace.get("ok")), workspace)
    media_caps = (results.get("mediaCapabilities") or {}).get("capabilities") or {}
    check("media_capabilities_asr_tts_image",
          media_caps.get("asr") is True and media_caps.get("tts") is True and media_caps.get("image") is True, media_caps)

    valid_tts = [row for row in tts if row.get("ok") and (row.get("wavBytes") or 0) > 44 and (row.get("durationMs") or 0) > 0]
    check("tts_all_voices_return_wav", len(valid_tts) == len(TTS_VOICES) == len(tts),
          [{"voice": row.get("voice"), "ok": row.get("ok"), "error": row.get("error"),
            "bytes": row.get("wavBytes"), "durationMs": row.get("durationMs")} for row in tts])
    check("tts_data_url_prefix_and_wav_header",
          all(row.get("audioDataUrlPrefix") == "data:audio/wav;base64,"
              and (row.get("wavHeader") or {}).get("riff") == "RIFF"
              and (row.get("wavHeader") or {}).get("wave") == "WAVE"
              and (row.get("wavHeader") or {}).get("audioFormat") == 1
              and (row.get("wavHeader") or {}).get("bitsPerSample") in (8, 16, 24, 32)
              for row in valid_tts) and bool(valid_tts),
          [row.get("wavHeader") for row in valid_tts])

    check("asr_audio_upload", ((asr.get("upload") or {}).get("status") == 200)
          and bool(((asr.get("upload") or {}).get("media") or {}).get("id")), asr.get("upload"))
    check("asr_returns_text", asr.get("status") == 200 and bool(asr.get("ok")) and bool(asr.get("text")),
          {"status": asr.get("status"), "textLength": asr.get("textLength")})
    check("asr_text_roundtrip_matches_tts",
          normalize_text(asr.get("text")) == normalize_text(tts_text) and bool(normalize_text(tts_text)),
          {"ttsText": tts_text, "asrText": asr.get("text")})

    check("image_upload", ((image.get("upload") or {}).get("status") == 200)
          and bool(((image.get("upload") or {}).get("media") or {}).get("id")), image.get("upload"))
    observations = image.get("observations") or []
    check("image_returns_observations", image.get("status") == 200 and bool(image.get("ok")) and bool(observations)
          and isinstance(image.get("recognizedProblem"), str), {"observations": len(observations),
                                                                "recognizedProblem": image.get("recognizedProblem")})
    check("image_recognizes_arithmetic_problem", "3" in str(image.get("recognizedProblem") or "")
          and "4" in str(image.get("recognizedProblem") or ""), image.get("recognizedProblem"))
    check("image_confirm_flow", ((image.get("confirm") or {}).get("status") == 200)
          and bool((image.get("confirm") or {}).get("ok"))
          and (image.get("confirm") or {}).get("statusField") == "confirmed", image.get("confirm"))

    tts_calls = [c for c in calls if c.get("model") == cfg.get("audioModel")]
    asr_calls = [c for c in calls if c.get("model") == cfg.get("asrModel")]
    image_calls = [c for c in calls if c.get("model") == cfg.get("imageModel")]
    text_calls = [c for c in calls if c.get("model") == cfg.get("textModel")]
    check("tts_calls_hit_deepseek_base_url",
          len(tts_calls) == len(TTS_VOICES) and all(c["host"] == "api.xiaomimimo.com" and c["status"] == 200 for c in tts_calls),
          [{"host": c["host"], "model": c["model"], "status": c["status"]} for c in tts_calls])
    check("asr_call_hit_deepseek_base_url",
          len(asr_calls) == 1 and asr_calls[0]["host"] == "api.xiaomimimo.com" and asr_calls[0]["status"] == 200,
          [{"host": c["host"], "model": c["model"], "status": c["status"]} for c in asr_calls])
    check("image_call_hit_deepseek_base_url",
          len(image_calls) == 1 and image_calls[0]["host"] == "api.xiaomimimo.com" and image_calls[0]["status"] == 200,
          [{"host": c["host"], "model": c["model"], "status": c["status"]} for c in image_calls])
    check("text_call_hit_opencode_with_text_model",
          len(text_calls) == 1 and "opencode.ai" in text_calls[0]["host"] and text_calls[0]["status"] == 200,
          [{"host": c["host"], "path": c["path"], "model": c["model"], "status": c["status"]} for c in text_calls])
    check("no_media_model_on_text_endpoint", all("opencode.ai" not in c["host"] for c in tts_calls + asr_calls + image_calls),
          [c["host"] for c in tts_calls + asr_calls + image_calls])
    check("no_deepseek_text_model_on_opencode_endpoint", all("xiaomideepseek" not in c["host"] for c in text_calls),
          [c["host"] for c in text_calls])

    media = [item for item in invocations if item.get("capability") in ("tts", "asr", "image")]
    media_ok = len(media) == len(TTS_VOICES) + 2 and all(item.get("status") == "succeeded" for item in media)
    check("media_invocations_recorded_succeeded", media_ok,
          [{"capability": item.get("capability"), "model": item.get("model"), "status": item.get("status")} for item in media])
    text_invocation = next((item for item in invocations if item.get("capability") == "text"), None)
    check("text_invocation_recorded_with_usage",
          bool(text_invocation) and isinstance(text_invocation.get("usage"), dict)
          and bool(text_invocation["usage"]), text_invocation)
    check("text_endpoint_returns_200", bool(text_calls) and text_calls[0]["status"] == 200, text_calls[:1])
    check("text_generation_content_returned", isinstance(text.get("content"), str) and bool(text.get("content")),
          text, advisory=True)
    check("text_invocation_status_succeeded", (text_invocation or {}).get("status") == "succeeded",
          (text_invocation or {}).get("status"), advisory=True)
    check("no_extra_paid_retry", (results.get("cost") or {}).get("retried") is not True,
          (results.get("cost") or {}).get("note"))

    check("env_not_modified", results.get("envSha256After") == results.get("envSha256Before"),
          {"before": results.get("envSha256Before"), "after": results.get("envSha256After")})
    check("text_model_unchanged_after_media_calls", cfg.get("textModel") == TEXT_MODEL
          and "opencode.ai" in host_of(cfg.get("textBaseUrl")), cfg.get("textModel"))
    return checks


def summarize(results):
    checks = results.get("checks") or []
    failed = [item["name"] for item in checks if not item["ok"] and not item.get("advisory")]
    return {
        "runId": results.get("runId"),
        "passed": bool(results.get("passed")),
        "checksTotal": len(checks),
        "checksFailed": failed,
        "advisoryChecks": [{"name": item["name"], "ok": item["ok"], "detail": item.get("detail")}
                           for item in checks if item.get("advisory")],
        "configuration": results.get("configuration"),
        "tts": [{"voice": r.get("voice"), "status": r.get("status"), "ok": r.get("ok"),
                 "modelFromResponse": r.get("modelFromResponse"), "wavBytes": r.get("wavBytes"),
                 "durationMs": r.get("durationMs"), "sampleRate": r.get("sampleRate"),
                 "channels": r.get("channels"), "bitsPerSample": r.get("bitsPerSample"),
                 "elapsedMs": r.get("elapsedMs"), "error": r.get("error")} for r in results.get("tts") or []],
        "asr": {"status": (results.get("asr") or {}).get("status"), "ok": (results.get("asr") or {}).get("ok"),
                "text": (results.get("asr") or {}).get("text"),
                "textLength": (results.get("asr") or {}).get("textLength"),
                "model": (results.get("asr") or {}).get("model"),
                "elapsedMs": (results.get("asr") or {}).get("elapsedMs"),
                "durationMs": (results.get("asr") or {}).get("durationMs"),
                "error": (results.get("asr") or {}).get("error")},
        "image": {"status": (results.get("image") or {}).get("status"),
                  "ok": (results.get("image") or {}).get("ok"),
                  "model": (results.get("image") or {}).get("modelFromResponse") or (results.get("image") or {}).get("model"),
                  "observations": (results.get("image") or {}).get("observations"),
                  "uncertainties": (results.get("image") or {}).get("uncertainties"),
                  "recognizedProblem": (results.get("image") or {}).get("recognizedProblem"),
                  "statusField": (results.get("image") or {}).get("statusField"),
                  "elapsedMs": (results.get("image") or {}).get("elapsedMs"),
                  "error": (results.get("image") or {}).get("error")},
        "text": results.get("text"),
        "recordedRequests": results.get("recordedRequests"),
        "invocations": results.get("invocations"),
        "artifacts": results.get("artifacts"),
    }


def write_evidence(results):
    run_dir = ROOT / ".tmp" / "media-verify" / str(results["runId"])
    results.setdefault("ttsText", TTS_TEXT)
    results["checks"] = evaluate(results)
    results["passed"] = all(item["ok"] for item in results["checks"] if not item.get("advisory"))
    results_path = run_dir / "results.json"
    results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    results.setdefault("artifacts", {})["results"] = rel(results_path)
    docs_dir = ROOT / "docs" / "redesign" / "第二轮整改" / "R4_证据" / "media"
    docs_dir.mkdir(parents=True, exist_ok=True)
    evidence_path = docs_dir / ("deepseek-media-verification-" + str(results["runId"]) + ".json")
    results["artifacts"]["evidence"] = rel(evidence_path)
    evidence_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return results


def main():
    parser = argparse.ArgumentParser(description="真实 DeepSeek TTS/ASR/图像理解链路验证")
    parser.add_argument("--image", default=str(ROOT / ".tmp" / "media-verify" / "inputs" / "arithmetic.png"))
    parser.add_argument("--text-max-tokens", type=int, default=256, help="文本探针 max_output_tokens（仅 1 次调用）")
    parser.add_argument("--recompute", default="", help="已有 run 目录：只重算检查项，不发起任何调用")
    args = parser.parse_args()

    if args.recompute:
        run_dir = Path(args.recompute)
        results = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
        results = write_evidence(results)
        print(json.dumps(summarize(results), ensure_ascii=False, indent=2))
        return 0 if results["passed"] else 1

    now = datetime.now().astimezone()
    run_id = now.strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / ".tmp" / "media-verify" / run_id
    (out_dir / "tts").mkdir(parents=True, exist_ok=True)
    env_path = ROOT / ".env"
    env_sha_before = sha256_file(env_path)

    config = replace(load_config(), data_dir=out_dir / "data",
                     auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False,
                     preserve_legacy_data=False)
    results = {
        "task": "task-26",
        "runId": run_id,
        "startedAt": now.isoformat(timespec="seconds"),
        "branch": "remediation/r1-r6-20261213",
        "ttsText": TTS_TEXT,
        "envSha256Before": env_sha_before,
        "configuration": {
            "dataDir": rel(config.data_dir),
            "textModel": config.model,
            "textBaseUrl": config.base_url,
            "textKeyPresent": bool(config.api_key),
            "audioBaseUrl": config.audio_base_url,
            "audioModel": config.audio_model,
            "audioKeyPresent": bool(config.audio_api_key),
            "asrModel": config.asr_model,
            "imageBaseUrl": config.image_base_url,
            "imageModel": config.image_model,
            "imageKeyPresent": bool(config.image_api_key),
            "requireLocalToken": config.require_local_token,
        },
        "checks": [],
        "account": {},
        "workspace": {},
        "mediaCapabilities": {},
        "tts": [],
        "asr": {},
        "image": {},
        "text": {},
        "recordedRequests": [],
        "invocations": [],
        "artifacts": {},
        "cost": {"known": False,
                 "note": "未从供应商获取本次调用账单；本 run 只发起 3 次 TTS + 1 次 ASR + 1 次图像 + 1 次文本，均为短文本/短音频/合成小图；未对失败调用自动付费重试。"},
    }

    recorder = RecordingTransport()
    provider = DeepSeekProvider(config, transport=recorder)
    app = create_app(config, provider=provider, start_jobs=False)
    username = "mediaverify-" + run_id

    with TestClient(app, base_url="http://127.0.0.1") as client:
        token = app.state.token
        headers = {"X-Xueya-Token": token}
        results["health"] = client.get("/api/health").json()

        register = client.post("/api/account/register",
                               json={"username": username, "password": ACCOUNT_PASSWORD,
                                     "confirmPassword": ACCOUNT_PASSWORD})
        results["account"] = {"username": username, "status": register.status_code,
                              "ok": bool(register.json().get("ok")), "error": register.json().get("error")}

        workspace = client.get("/api/learning/workspace", headers=headers)
        workspace_payload = workspace.json()
        results["workspace"] = {"status": workspace.status_code, "ok": workspace_payload.get("ok"),
                                "capabilities": (workspace_payload.get("result") or {}).get("capabilities"),
                                "artifactCount": len((workspace_payload.get("result") or {}).get("artifacts") or [])}

        caps_response = client.get("/api/learning/media-workspace/workspace?courseId=course-default", headers=headers)
        caps_payload = caps_response.json()
        results["mediaCapabilities"] = {"status": caps_response.status_code, "ok": caps_payload.get("ok"),
                                        "capabilities": (caps_payload.get("result") or {}).get("capabilities"),
                                        "voices": (caps_payload.get("result") or {}).get("voices")}

        first_wav = first_info = first_voice = None
        for voice in TTS_VOICES:
            started = time.monotonic()
            response = client.post("/api/tts", json={"text": TTS_TEXT, "voice": voice}, headers=headers)
            elapsed = round((time.monotonic() - started) * 1000)
            try:
                payload = response.json()
            except ValueError:
                payload = {"ok": False, "error": "NON_JSON_RESPONSE"}
            row = {"voice": voice, "status": response.status_code, "ok": bool(payload.get("ok")),
                   "error": payload.get("error"), "fallback": payload.get("fallback"),
                   "modelFromResponse": payload.get("model"), "elapsedMs": elapsed,
                   "responseBytes": len(response.content)}
            audio = payload.get("audio")
            if isinstance(audio, str) and audio.startswith("data:audio/wav;base64,"):
                raw = base64.b64decode(audio.split(",", 1)[1], validate=True)
                row["audioDataUrlPrefix"] = "data:audio/wav;base64,"
                row["audioBase64Chars"] = len(audio) - len("data:audio/wav;base64,")
                row["wavBytes"] = len(raw)
                row["wavSha256"] = hashlib.sha256(raw).hexdigest()[:32]
                row["wavHeader"] = wav_header(raw)
                info = None
                try:
                    info = wav_info(raw)
                    row["durationMs"] = round(info["durationMs"], 1)
                    row["sampleRate"] = info["rate"]
                    row["channels"] = info["channels"]
                    row["bitsPerSample"] = info["width"] * 8
                except Exception as error:  # noqa: BLE001 - 证据记录，不中断链路
                    row["wavInfoError"] = "%s: %s" % (type(error).__name__, error)
                wav_path = out_dir / "tts" / ("tts-" + slug(voice) + ".wav")
                wav_path.write_bytes(raw)
                row["savedAs"] = rel(wav_path)
                if first_wav is None:
                    first_wav, first_info, first_voice = raw, info, voice
            results["tts"].append(row)
        results["artifacts"]["ttsDir"] = rel(out_dir / "tts")

        asr = {"model": config.asr_model, "sourceVoice": first_voice}
        if first_wav and first_info:
            duration_ms = int(math.ceil(first_info["durationMs"]))
            asr["durationMs"] = duration_ms
            asr["wavBytes"] = len(first_wav)
            upload = client.post(
                "/api/learning/media/upload?name=tts-" + slug(first_voice or "voice") + ".wav&durationMs=" + str(duration_ms),
                content=first_wav, headers={**headers, "Content-Type": "audio/wav"})
            upload_payload = upload.json()
            media = upload_payload.get("result") or {}
            asr["upload"] = {"status": upload.status_code, "ok": bool(upload_payload.get("ok")),
                             "error": upload_payload.get("error"),
                             "media": {k: media.get(k) for k in ("id", "version", "kind", "mime", "startMs", "endMs", "durationMs", "name")}}
            if media.get("id"):
                segment = {"id": media["id"], "version": str(media.get("version", "1")),
                           "startMs": 0, "endMs": duration_ms}
                started = time.monotonic()
                response = client.post("/api/learning/media/transcribe", json={"segments": [segment]}, headers=headers)
                elapsed = round((time.monotonic() - started) * 1000)
                payload = response.json()
                result = payload.get("result") or {}
                asr.update({"status": response.status_code, "ok": bool(payload.get("ok")),
                            "error": payload.get("error"), "elapsedMs": elapsed,
                            "text": result.get("text"), "textLength": len(result.get("text") or ""),
                            "transcriptionStatus": result.get("status"),
                            "segments": [{"startMs": s.get("startMs"), "endMs": s.get("endMs"),
                                          "text": s.get("text"), "timestampPrecision": s.get("timestampPrecision")}
                                         for s in result.get("segments") or []]})
        results["asr"] = asr

        image = {"question": IMAGE_QUESTION, "model": config.image_model}
        image_path = Path(args.image)
        if image_path.exists():
            png = image_path.read_bytes()
            image["inputImage"] = {"path": rel(image_path), "bytes": len(png), "sha256": hashlib.sha256(png).hexdigest()}
            upload = client.post("/api/learning/media/upload?name=arithmetic.png",
                                 content=png, headers={**headers, "Content-Type": "image/png"})
            upload_payload = upload.json()
            media = upload_payload.get("result") or {}
            image["upload"] = {"status": upload.status_code, "ok": bool(upload_payload.get("ok")),
                               "error": upload_payload.get("error"),
                               "media": {k: media.get(k) for k in ("id", "version", "kind", "mime", "name")}}
            if media.get("id"):
                started = time.monotonic()
                response = client.post("/api/learning/media/recognize",
                                       json={"id": media["id"], "version": str(media.get("version", "1")),
                                             "question": IMAGE_QUESTION}, headers=headers)
                elapsed = round((time.monotonic() - started) * 1000)
                payload = response.json()
                artifact = payload.get("result") or {}
                content = artifact.get("content") or {}
                image.update({"status": response.status_code, "ok": bool(payload.get("ok")),
                              "error": payload.get("error"), "elapsedMs": elapsed,
                              "revision": artifact.get("revision"),
                              "observations": content.get("observations"),
                              "uncertainties": content.get("uncertainties"),
                              "inferences": content.get("inferences"),
                              "recognizedProblem": content.get("recognizedProblem"),
                              "statusField": content.get("status"),
                              "modelFromResponse": content.get("model"),
                              "requiresRecognitionConfirmation": content.get("requiresRecognitionConfirmation")})
                if payload.get("ok") and artifact.get("revision") is not None:
                    confirm = client.post("/api/learning/media/confirm",
                                          json={"id": media["id"], "expectedRevision": artifact["revision"],
                                                "operationId": "confirm-" + run_id, "confirmed": True,
                                                "correctedProblem": content.get("recognizedProblem") or "图中题目"},
                                          headers=headers)
                    confirm_payload = confirm.json()
                    confirmed = confirm_payload.get("result") or {}
                    image["confirm"] = {"status": confirm.status_code, "ok": bool(confirm_payload.get("ok")),
                                        "error": confirm_payload.get("error"), "revision": confirmed.get("revision"),
                                        "statusField": (confirmed.get("content") or {}).get("status")}
        else:
            image["inputImage"] = {"path": str(image_path), "error": "IMAGE_NOT_FOUND"}
        results["image"] = image

        meta_row = app.state.platform.db.one("SELECT value FROM meta WHERE key=?", ("local-account-v1",))
        owner = account_owner(json.loads(meta_row["value"])) if meta_row else None

        async def text_probe():
            messages = [{"role": "user", "content": "只回答一个数字：1+1 等于几？"}]
            started = time.monotonic()
            try:
                with bind_owner(owner):
                    scope = app.state.platform.scope("course-default")
                    result = await app.state.provider.generate(messages, scope=scope,
                                                               max_output_tokens=args.text_max_tokens,
                                                               timeout=20, thinking={"type": "disabled"})
                return {"content": result.get("content"), "model": result.get("model"),
                        "usage": result.get("usage"), "finishReason": result.get("finishReason"),
                        "requestedMaxOutputTokens": args.text_max_tokens,
                        "elapsedMs": round((time.monotonic() - started) * 1000)}
            except Exception as error:  # noqa: BLE001 - 记录而不是重试付费调用
                return {"error": "%s: %s" % (type(error).__name__, getattr(error, "code", "")),
                        "requestedMaxOutputTokens": args.text_max_tokens,
                        "elapsedMs": round((time.monotonic() - started) * 1000)}

        results["text"] = client.portal.call(text_probe)

        invocations = []
        for row in app.state.platform.db.all(
                "SELECT id,status,provider,usage_json,billing_status,at FROM invocations ORDER BY at,id"):
            context_row = app.state.platform.db.one("SELECT value FROM meta WHERE key=?",
                                                    ("invocation-context:" + row["id"],))
            context = json.loads(context_row["value"]) if context_row else {}
            invocations.append({"id": row["id"], "status": row["status"], "provider": row["provider"],
                                "capability": context.get("capability"), "model": context.get("model"),
                                "jobId": context.get("jobId"),
                                "billingStatus": row["billing_status"],
                                "usage": json.loads(row["usage_json"]) if row["usage_json"] else None})
        results["invocations"] = invocations

    results["recordedRequests"] = recorder.records
    results["envSha256After"] = sha256_file(env_path)
    results["finishedAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
    results = write_evidence(results)
    print(json.dumps(summarize(results), ensure_ascii=False, indent=2))
    return 0 if results["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
