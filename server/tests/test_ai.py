import httpx
import pytest

from app import ai
from app.config import get_settings


async def test_ai_disabled_by_default(member):
    assert (await member.get("/api/ai/status")).json() == {"enabled": False, "model": None}
    resp = await member.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "你好"}]})
    assert resp.status_code == 503


@pytest.fixture
def fake_llm(monkeypatch):
    """用 httpx MockTransport 模拟一个 OpenAI 兼容的大模型服务。"""
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.content)
        seen["body"] = body
        seen["auth"] = request.headers.get("authorization")
        if body["stream"]:
            chunks = [
                'data: {"choices":[{"delta":{"content":"你"}}]}',
                'data: {"choices":[{"delta":{"content":"好"}}]}',
                "data: [DONE]",
            ]
            return httpx.Response(200, text="\n\n".join(chunks), headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "这是摘要"}}]})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(ai.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "ai_api_key", "sk-local")
    return seen


async def test_chat_with_page_context(member, fake_llm):
    page = (await member.post("/api/pages", json={"title": "会议纪要"})).json()
    resp = await member.post(
        "/api/ai/chat", json={"messages": [{"role": "user", "content": "总结一下"}], "page_id": page["id"]}
    )
    assert resp.status_code == 200
    assert resp.json() == {"content": "这是摘要"}
    assert fake_llm["auth"] == "Bearer sk-local"
    assert fake_llm["body"]["messages"][0]["role"] == "system"
    assert "会议纪要" in fake_llm["body"]["messages"][0]["content"]


async def test_chat_stream(member, fake_llm):
    resp = await member.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "hi"}], "stream": True})
    assert resp.status_code == 200
    assert '"content": "你"' in resp.text and resp.text.rstrip().endswith("[DONE]")


async def test_summarize(member, fake_llm):
    page = (await member.post("/api/pages", json={"title": "方案"})).json()
    resp = await member.post(f"/api/ai/pages/{page['id']}/summarize")
    assert resp.json()["content"] == "这是摘要"
