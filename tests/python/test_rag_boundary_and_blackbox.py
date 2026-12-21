"""Unit tests for RAG Platform Boundary & Blackbox Protection (Specs 3.5 - 3.9).
No external network or billed calls.
"""
import io
import pytest
from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.config import Config
from backend.xueya.common import Scope
from backend.xueya.rag_http import install_rag
from backend.xueya.rag_service import RagService
from backend.xueya.rag_scope_adapter import (
    ScopeAdapter,
    is_platform_document,
    is_platform_source,
    public_source_projection,
    sanitize_event,
    sanitize_tool_call,
)


def test_public_source_projection_keeps_platform_text_and_metadata():
    platform_source = {
        "id": "chunk-test1",
        "title": "数据结构与算法",
        "location": "第1章第2节",
        "quote": "栈是只能在表尾进行插入和删除操作的线性表。",
        "documentId": "doc-preset",
        "version": 1,
        "isPlatform": True,
    }
    projected = public_source_projection(platform_source)
    assert projected["id"] == "chunk-test1"
    assert projected["title"] == "数据结构与算法"
    assert projected["location"] == "第1章第2节"
    assert projected["isPlatform"] is True
    # Approved public knowledge retains its original quote text.
    assert projected["quote"] == platform_source["quote"]
    assert "protected" not in projected

    # Personal source retains quote if provided
    personal_source = {
        "id": "chunk-personal1",
        "title": "我的复习笔记",
        "location": "第1页",
        "quote": "这是我个人的复习重点。",
        "documentId": "doc-mine",
        "version": 1,
        "isPlatform": False,
    }
    projected_personal = public_source_projection(personal_source)
    assert projected_personal["quote"] == "这是我个人的复习重点。"
    assert projected_personal["isPlatform"] is False


def test_sanitize_tool_call_and_events_keep_public_text():
    tool_call = {
        "id": "1",
        "tool": "search_materials",
        "arguments": {"query": "栈"},
        "status": "completed",
        "data": {
            "sources": [
                {
                    "id": "chunk-preset",
                    "title": "教材第3章",
                    "location": "第90页",
                    "quote": "公共平台原文保留",
                    "isPlatform": True,
                }
            ]
        }
    }
    sanitized = sanitize_tool_call(tool_call)
    assert sanitized["data"]["sources"][0]["quote"] == "公共平台原文保留"

    event = {
        "type": "done",
        "ok": True,
        "answer": "栈是先进后出结构",
        "sources": ["chunk-preset"],
        "sourceObjects": [
            {
                "id": "chunk-preset",
                "title": "教材第3章",
                "location": "第90页",
                "quote": "公共平台原文保留",
                "isPlatform": True,
            }
        ],
        "toolCalls": [tool_call],
        "claims": [
            {
                "text": "栈是先进后出",
                "evidence": [{"sourceId": "chunk-preset", "quote": "公共平台原文保留"}]
            }
        ]
    }
    sanitized_event = sanitize_event(event)
    assert sanitized_event["answer"] == "栈是先进后出结构"
    assert sanitized_event["sourceObjects"][0]["quote"] == "公共平台原文保留"
    assert sanitized_event["toolCalls"][0]["data"]["sources"][0]["quote"] == "公共平台原文保留"
    assert sanitized_event["claims"][0]["evidence"][0]["quote"] == "公共平台原文保留"


def test_platform_blackbox_http_endpoints(tmp_path, http_root):
    app = install_rag(create_app(Config(root=http_root, data_dir=tmp_path / "http-data")))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        token = client.get("/api/platform/bootstrap").json()["token"]
        headers = {"X-Xueya-Token": token}

        # 1. Upload a platform document
        rag = app.state.rag
        scope = app.state.platform.scope("course-default")
        # Ingest a platform document
        import asyncio
        from tests.python.test_rag import completed
        job = rag.upload(scope, b"# Preset\nPlatform textbook text.", "week1_intro.md", "idemp-preset")
        asyncio.run(completed(app.state.platform, job))
        doc_id = app.state.platform.repo.all(scope, "document")[-1]["id"]

        # Mark document as platform
        saved_doc = app.state.platform.repo.read(scope, "document", doc_id)
        app.state.platform.repo.put(scope, "document", doc_id, {**saved_doc["value"], "isPlatform": True}, saved_doc["version"])

        # 2. Public platform knowledge is approved public: original and export
        # remain available within its owning scope and retain their text.
        res_orig = client.get(f"/api/platform/rag/original?documentId={doc_id}", headers=headers)
        assert res_orig.status_code == 200
        assert b"Platform textbook text." in res_orig.content

        # 3. Export returns real parsed chunks/text without protection stripping.
        res_exp = client.get(f"/api/platform/rag/export?documentId={doc_id}", headers=headers)
        assert res_exp.status_code == 200
        exported = res_exp.json()
        assert "Platform textbook text." in res_exp.text
        assert "Platform textbook text." in exported["artifact"]["text"]
        assert exported["document"]["id"] == doc_id

        # A source without its own isPlatform flag still inherits public platform
        # identity from the server-owned document, through read/list/search.
        source = next(s for s in app.state.platform.repo.all(scope, 'source')
                      if 'Platform textbook text.' in s['quote'])
        read = client.get('/api/platform/rag/read',params={'sourceId':source['id']},headers=headers)
        assert read.status_code == 200
        assert read.json()['source']['isPlatform'] is True
        assert 'Platform textbook text.' in read.json()['source']['quote']
        entities=client.get('/api/platform/entities?kind=source',headers=headers)
        assert 'Platform textbook text.' in entities.text
        from backend.xueya.rag_scope_adapter import public_api_value
        payload={'type':'done','answer':'这是AI整理的解释','sourceObjects':[{'id':source['id'],'quote':'Platform textbook text.'}],
                 'toolCalls':[{'data':{'source':{'id':source['id'],'quote':'Platform textbook text.'}}}]}
        projected=public_api_value(app.state.platform,payload)
        assert projected['answer']==payload['answer']
        assert projected['sourceObjects'][0]['quote'] == 'Platform textbook text.'
        assert projected['toolCalls'][0]['data']['source']['quote'] == 'Platform textbook text.'

        # 4. Now upload a user's personal document; private access still works.
        personal_job = rag.upload(scope, b"# Personal\nMy private notes.", "personal_notes.md", "idemp-personal")
        asyncio.run(completed(app.state.platform, personal_job))
        personal_id = next(d["id"] for d in app.state.platform.repo.all(scope, "document") if d["name"] == "personal_notes.md")

        # Personal document download MUST be allowed
        res_pers = client.get(f"/api/platform/rag/original?documentId={personal_id}", headers=headers)
        assert res_pers.status_code == 200
        assert b"My private notes" in res_pers.content
