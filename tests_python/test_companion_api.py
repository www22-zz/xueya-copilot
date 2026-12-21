"""HTTP contract tests for /api/learning/space/companion/chat (isolated data dir)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.xueya.account_scope import account_owner  # noqa: E402
from backend.xueya.app import create_app  # noqa: E402
from backend.xueya.companion_api import install_companion  # noqa: E402
from backend.xueya.companion_knowledge import KNOWN_ROUTES, GuideKnowledge  # noqa: E402
from backend.xueya.config import Config  # noqa: E402
from tests_python.test_companion_knowledge import (  # noqa: E402
    FAKE_IDENTITY,
    _fake_vector,
    build_fake_index,
)


class FakeProvider:
    class config:
        api_key = "test-only"
        model = "fake-model"
        max_output_tokens = 4096

    def __init__(self, answer="模型回答：算法学习入口是 #space/practice/hot100。"):
        self.answer, self.calls = answer, []

    async def generate(self, messages, *, scope=None, temperature=.2, timeout=25,
                       max_output_tokens=None, thinking=None, response_format=None, model=None):
        self.calls.append("generate")
        return {"content": self.answer, "model": "fake-model", "usage": {}}

    async def stream(self, messages, *, scope=None, timeout=60, max_output_tokens=None,
                     thinking=None, response_format=None, fresh_connection=False):
        self.calls.append("stream")
        yield {"type": "content", "text": "通用回答：", "model": "fake-model"}
        yield {"type": "content", "text": "你好，今天也一起学习吧。", "model": "fake-model"}


class CapturingProvider(FakeProvider):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.messages = []

    async def stream(self, messages, **kwargs):
        self.messages.append([dict(message) for message in messages])
        async for event in super().stream(messages, **kwargs):
            yield event


class LedgerEmbedding:
    """Mock query embedding that records the caller scope in the real ledger table."""

    identity = FAKE_IDENTITY

    def __init__(self, platform):
        self.platform, self.scopes = platform, []

    async def embed(self, scope, texts, *, query=False):
        assert query is True and len(texts) == 1
        self.scopes.append((scope.user_id, scope.course_id))
        invocation_id = "mock-embed-%04d" % len(self.scopes)
        at = "2026-01-01T00:00:00+00:00"
        self.platform.db.execute(
            "INSERT INTO invocations(id,user_id,course_id,status,provider,request_hash,at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (invocation_id, scope.user_id, scope.course_id, "succeeded", "mock-embedding",
             "hash-" + invocation_id, at, at))
        return [_fake_vector(texts[0])]


def make_app(tmp_path: Path):
    app = create_app(Config(root=ROOT, data_dir=tmp_path / "data", api_key="", platform_enabled=True,
                            auto_import_demo=False, auto_import_corpus=False, auto_import_stack=False,
                            preserve_legacy_data=True))
    _, knowledge = build_fake_index(tmp_path)
    # The fake index lives under tmp_path/materials/system-guide; point the
    # knowledge instance at it (same class the host builds lazily).
    app_knowledge = GuideKnowledge(tmp_path, identity=FAKE_IDENTITY,
                                   embed_query=lambda text: _value(_fake_vector(text)))
    install_companion(app, knowledge=app_knowledge)
    return app


async def _value(value):
    return value


def client_for(app):
    return TestClient(app, base_url="http://127.0.0.1")


def chat(client, token, question, history=None):
    return client.post("/api/learning/space/companion/chat",
                       headers={"x-xueya-token": token},
                       json={"question": question, "history": history or [], "courseId": "course-default"})


def login_account(client, username, *, register=False):
    response = client.post("/api/account/" + ("register" if register else "login"),
                           json={"username": username, "password": "Fixture123", "confirmPassword": "Fixture123"})
    assert response.status_code == 200, response.text
    return {"x-xueya-token": client.get("/api/platform/bootstrap").json()["token"]}


def provider_history(messages):
    data = json.loads(messages[-1]["content"].split("\n", 1)[1])
    return data["history"]


def test_system_question_uses_guide_and_reports_links(tmp_path):
    app = make_app(tmp_path)
    with client_for(app) as client:
        token = app.state.token
        app.state.provider = FakeProvider()
        response = chat(client, token, "错题本在哪里")
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        reply = body["reply"]
        assert reply["status"] == "ok" and reply["route"] == "system"
        assert reply["engine"] == "guide-rag"
        assert "#space/practice/hot100" in reply["answer"]
        assert reply["sources"], "guide snippets must be returned for the model answer"
        assert reply["links"], "real page links must be returned"
        assert all(link["hash"] in KNOWN_ROUTES for link in reply["links"])
        assert reply["modelUsed"] == "fake-model"
        assert reply["answerStatus"] == "answered"


def test_system_question_degrades_to_local_guide_when_model_unavailable(tmp_path):
    app = make_app(tmp_path)
    with client_for(app) as client:
        token = app.state.token  # default host provider has no api_key
        response = chat(client, token, "算法练习在哪里")
        reply = response.json()["reply"]
        assert reply["status"] == "ok" and reply["route"] == "system"
        assert reply["engine"] == "local-guide"
        assert "#space/" in reply["answer"]
        assert reply["sources"] and reply["links"]
        assert any("MODEL_UNAVAILABLE" in warning for warning in reply["warnings"])


def test_unknown_feature_is_not_found_without_inventing_entry(tmp_path):
    app = make_app(tmp_path)
    with client_for(app) as client:
        token = app.state.token
        app.state.provider = FakeProvider()
        response = chat(client, token, "系统有没有 AI 画图")
        reply = response.json()["reply"]
        assert reply["status"] == "not_found" and reply["route"] == "system"
        assert reply["answer"].strip()
        assert "没有找到" in reply["answer"]
        assert reply["sources"] == []
        assert all(link["hash"] in KNOWN_ROUTES for link in reply["links"])
        assert reply["answerStatus"] == "not_found"


def test_general_question_uses_general_chat(tmp_path):
    app = make_app(tmp_path)
    with client_for(app) as client:
        token = app.state.token
        app.state.provider = FakeProvider()
        response = chat(client, token, "今天天气怎么样", history=[{"role": "user", "content": "你好"},
                                                                {"role": "assistant", "content": "你好呀"}])
        reply = response.json()["reply"]
        assert reply["status"] == "ok" and reply["route"] == "general"
        assert reply["engine"] == "general-chat"
        assert "你好" in reply["answer"]
        assert reply["sources"] == [] and reply["links"] == []


def test_general_question_reports_unavailable_without_network(tmp_path):
    app = make_app(tmp_path)
    with client_for(app) as client:
        token = app.state.token
        response = chat(client, token, "今天天气怎么样")
        reply = response.json()["reply"]
        assert reply["status"] == "unavailable" and reply["route"] == "general"
        assert reply["answer"].strip()
        assert reply["sources"] == [] and reply["links"] == []
        assert any("GENERAL_CHAT_UNAVAILABLE" in warning for warning in reply["warnings"])


def test_endpoint_requires_token_and_valid_question(tmp_path):
    app = make_app(tmp_path)
    with client_for(app) as client:
        unauthenticated = client.post("/api/learning/space/companion/chat", json={"question": "错题本在哪里"})
        assert unauthenticated.status_code == 403
        assert unauthenticated.json()["error"] == "AUTH_REQUIRED"
        empty = chat(client, app.state.token, "")
        assert empty.status_code == 400
        assert empty.json()["error"] == "EMPTY_QUESTION"


def test_guide_endpoint_reports_manifest(tmp_path):
    app = make_app(tmp_path)
    with client_for(app) as client:
        response = client.get("/api/learning/space/companion/guide", headers={"x-xueya-token": app.state.token})
        assert response.status_code == 200
        guide = response.json()["guide"]
        assert guide["installed"] is True and guide["loaded"] is True
        assert guide["chunks"] > 0 and guide["documents"] > 0
        assert guide["model"] == "fake-guide-model"
        assert guide["dimension"] == 8


def test_long_history_is_accepted_and_bounded_identically_for_chat_and_stream(tmp_path):
    app = make_app(tmp_path)
    with client_for(app) as client:
        token = app.state.token
        provider = CapturingProvider()
        app.state.provider = provider
        history = [
            {"role": "user" if index % 2 == 0 else "assistant",
             "content": f"消息{index:02d}-" + "汉" * 4000}
            for index in range(12)
        ]
        payload = {"question": "今天天气怎么样", "history": history, "courseId": "course-default"}
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        assert len(raw) > 65536, "the request must exceed the old 64KB companion limit"
        headers = {"x-xueya-token": token, "content-type": "application/json"}

        response = client.post("/api/learning/space/companion/chat", headers=headers, content=raw)
        assert response.status_code == 200, response.text
        assert response.json()["reply"]["status"] == "ok"

        with client.stream("POST", "/api/learning/space/companion/stream", headers=headers, content=raw) as streamed:
            assert streamed.status_code == 200
            body = "".join(streamed.iter_text())
        events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
        assert events[-1]["type"] == "done" and events[-1]["reply"]["status"] == "ok"

        assert len(provider.messages) == 2
        sent_chat, sent_stream = (provider_history(messages) for messages in provider.messages)
        assert sent_chat == sent_stream
        sent = sent_chat
        assert len(sent) == 4 and len(sent) <= 12
        assert sent[-1]["role"] == "assistant" and sent[-1]["content"].startswith("消息11-")
        assert sent[0]["content"].startswith("消息08-")
        assert all(len(item["content"]) <= 4000 for item in sent)
        assert sum(len(item["content"]) for item in sent) == 16000


def test_two_account_guide_embeddings_record_each_caller_owner_in_ledger(tmp_path):
    build_fake_index(tmp_path)
    app = create_app(Config(root=tmp_path, data_dir=tmp_path / "data", api_key="", platform_enabled=True,
                            auto_import_demo=False, auto_import_corpus=False, auto_import_stack=False,
                            preserve_legacy_data=True), start_jobs=False)
    with client_for(app) as client:
        platform = app.state.platform
        embedding = LedgerEmbedding(platform)
        app.state.rag.embedding = embedding
        app.state.provider = FakeProvider()
        payload = {"question": "算法练习在哪里", "courseId": "course-default"}

        alice = login_account(client, "alice", register=True)
        first = client.post("/api/learning/space/companion/chat", headers=alice, json=payload)
        assert first.status_code == 200, first.text
        cached = app.state.companion_knowledge
        assert cached is not None and first.json()["reply"]["route"] == "system"

        bobby = login_account(client, "bobby", register=True)
        second = client.post("/api/learning/space/companion/chat", headers=bobby, json=payload)
        assert second.status_code == 200, second.text
        assert second.json()["reply"]["route"] == "system"
        assert app.state.companion_knowledge is cached, "the cached guide knowledge is shared across accounts"

        alice_owner = account_owner(app.state.account.find("alice")[0])
        bobby_owner = account_owner(app.state.account.find("bobby")[0])
        assert embedding.scopes == [(alice_owner, "course-default"), (bobby_owner, "course-default")]
        rows = platform.db.all(
            "SELECT id,user_id,course_id FROM invocations WHERE provider=? ORDER BY id", ("mock-embedding",))
        assert [(row["id"], row["user_id"], row["course_id"]) for row in rows] == [
            ("mock-embed-0001", alice_owner, "course-default"),
            ("mock-embed-0002", bobby_owner, "course-default"),
        ]
