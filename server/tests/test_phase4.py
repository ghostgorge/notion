"""第四阶段：检索索引、混合检索、知识问答（引用与权限）、写作助手。

向量模型与大模型都用 MockTransport 模拟：向量按字的二元组哈希，并把若干近义词归一，
这样「差旅报销」能在语义上匹配到只写了「出差费用」的文档，而关键词匹配不到。
"""

import hashlib
import json
import math
import re

import httpx
import pytest
from sqlalchemy import func, select

from app import ai, semantic, worker
from app.config import get_settings
from app.db import SessionLocal
from app.models import Chunk, Job

DIM = 64
SYNONYMS = {"差旅": "出差", "报销": "费用", "开销": "费用", "休假": "年假", "请假": "年假", "vacation": "年假"}


def fake_vector(text: str) -> list[float]:
    for a, b in SYNONYMS.items():
        text = text.replace(a, b)
    v = [0.0] * DIM
    grams = re.findall(r"[a-z0-9]+", text.lower())
    han = "".join(re.findall(r"[\u4e00-\u9fff]", text))
    grams += [han[i : i + 2] for i in range(len(han) - 1)]
    for g in grams:
        h = int(hashlib.md5(g.encode()).hexdigest(), 16)
        v[h % DIM] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


@pytest.fixture
def vectors(monkeypatch):
    calls = {"n": 0, "texts": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.url.path.endswith("/embeddings") and body["model"] == "bge-m3"
        calls["n"] += 1
        calls["texts"] += len(body["input"])
        return httpx.Response(200, json={"data": [{"index": i, "embedding": fake_vector(t)} for i, t in enumerate(body["input"])]})

    s = get_settings()
    monkeypatch.setattr(s, "embedding_enabled", True)
    monkeypatch.setattr(s, "embedding_base_url", "http://embed.local/v1")
    monkeypatch.setattr(semantic, "transport", httpx.MockTransport(handler))
    return calls


@pytest.fixture
def llm(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen["messages"] = body["messages"]
        if body["stream"]:
            chunks = [f'data: {json.dumps({"choices": [{"delta": {"content": c}}]}, ensure_ascii=False)}' for c in ["出差补贴", "为每天 300 元", " [1]"]]
            return httpx.Response(200, text="\n\n".join(chunks + ["data: [DONE]"]), headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "每天 300 元 [1]"}}]})

    s = get_settings()
    monkeypatch.setattr(s, "ai_enabled", True)
    monkeypatch.setattr(ai, "transport", httpx.MockTransport(handler))
    return seen


def sse(text: str) -> list:
    out = []
    for line in text.splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            out.append(json.loads(line[6:]))
    return out


async def _doc(client, title, md, **kw):
    resp = await client.post("/api/pages", json={"title": title, "markdown": md, **kw})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _index_all():
    async with SessionLocal() as session:
        await semantic.sweep(session)
        await session.commit()
    await worker.run_pending()


# ------------------------------------------------------------------ 切分与索引


def test_chunking():
    text = "\n".join(f"第{i}段：" + "内容" * 40 for i in range(20))
    chunks = semantic.chunk_text(text, size=300, overlap=40)
    assert len(chunks) > 5 and all(len(c) <= 300 + 40 + 1 for c in chunks)
    long = "很长的句子。" * 200
    assert all(len(c) <= 300 + 41 for c in semantic.chunk_text(long, size=300, overlap=40))
    assert semantic.chunk_text("   \n\n  ") == []


async def test_index_and_skip_unchanged(member, vectors):
    pid = await _doc(member, "差旅制度", "员工出差的住宿费用按城市分级报销。\n\n一线城市每晚不超过 600 元。")
    await _index_all()
    async with SessionLocal() as session:
        chunks = (await session.execute(select(Chunk).where(Chunk.page_id == pid))).scalars().all()
        assert chunks and all(c.embedding is not None for c in chunks)
        assert "一线城市" in chunks[0].text
    before = vectors["n"]
    # 再次巡检：内容没变，不会再调用向量模型
    await _index_all()
    assert vectors["n"] == before
    # 修改正文后重新索引
    await member.post(f"/api/pages/{pid}/content", json={"content": "二线城市每晚不超过 450 元。"})
    await worker.run_pending()
    async with SessionLocal() as session:
        texts = " ".join((await session.execute(select(Chunk.text).where(Chunk.page_id == pid))).scalars())
    assert "二线城市" in texts and vectors["n"] > before


async def test_index_without_embeddings_then_backfill(member, monkeypatch, vectors):
    monkeypatch.setattr(get_settings(), "embedding_enabled", False)
    pid = await _doc(member, "周报", "本周完成了统一登录对接。")
    await _index_all()
    async with SessionLocal() as session:
        c = (await session.execute(select(Chunk).where(Chunk.page_id == pid))).scalar_one()
        assert c.embedding is None
    # 启用向量模型后，巡检会补齐缺失的向量
    monkeypatch.setattr(get_settings(), "embedding_enabled", True)
    await _index_all()
    async with SessionLocal() as session:
        c = (await session.execute(select(Chunk).where(Chunk.page_id == pid))).scalar_one()
        assert c.embedding is not None


async def test_rows_and_files_are_indexed(member, vectors):
    db = (await member.post("/api/pages", json={"title": "供应商", "kind": "database"})).json()
    await member.post(f"/api/databases/{db['id']}/rows", json={"title": "星河科技"})
    pid = await _doc(member, "合同归档", "见附件")
    up = await member.post("/api/files", files={"file": ("合同.txt", "甲方应在验收后三十日内付款".encode(), "text/plain")}, data={"page_id": pid})
    assert up.status_code == 201
    await worker.run_pending()
    await _index_all()
    async with SessionLocal() as session:
        texts = list((await session.execute(select(Chunk.text, Chunk.file_id))).all())
    assert any("星河科技" in t for t, _ in texts)
    assert any("三十日内付款" in t and fid is not None for t, fid in texts)


# ------------------------------------------------------------------ 混合检索


async def test_hybrid_search(member, other, vectors):
    pid = await _doc(member, "出差费用标准", "员工出差期间每天补贴 300 元，住宿按发票实报实销。")
    secret = await _doc(member, "高管出差费用", "高管出差每天补贴 800 元。", private=True)
    await _doc(member, "食堂菜单", "周一红烧肉，周二清蒸鱼。")
    await _index_all()

    kw = (await member.get("/api/search", params={"q": "差旅报销", "mode": "keyword"})).json()
    assert kw == []  # 原文中没有这几个字
    hits = (await member.get("/api/search", params={"q": "差旅报销"})).json()
    assert hits and hits[0]["id"] in (pid, secret) and hits[0]["match"] == "semantic"
    assert all(h["title"] != "食堂菜单" for h in hits[:2])
    # 关键词与语义都命中
    both = (await member.get("/api/search", params={"q": "出差费用"})).json()
    assert both[0]["match"] == "both"
    # 他人的私人页面不会出现在语义结果中
    others = (await other.get("/api/search", params={"q": "差旅报销"})).json()
    assert secret not in {h["id"] for h in others} and pid in {h["id"] for h in others}


async def test_search_falls_back_when_embedding_down(member, monkeypatch, vectors):
    await _doc(member, "年假规定", "工作满一年享有 5 天年假。")
    await _index_all()
    monkeypatch.setattr(semantic, "transport", httpx.MockTransport(lambda r: httpx.Response(500)))
    hits = (await member.get("/api/search", params={"q": "年假"})).json()
    assert hits and hits[0]["match"] == "keyword"


# ------------------------------------------------------------------ 知识问答


async def test_ask_with_citations_and_permissions(member, other, vectors, llm):
    pid = await _doc(member, "出差费用标准", "员工出差期间每天补贴 300 元。")
    secret = await _doc(member, "高管待遇", "高管出差每天补贴 800 元。", private=True)
    await _index_all()

    resp = await other.post("/api/ai/ask", json={"question": "差旅补贴是多少？"})
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
    events = sse(resp.text)
    sources = events[0]["sources"]
    assert sources[0]["page_id"] == pid and sources[0]["n"] == 1 and "semantic" in sources[0]["match"]
    assert secret not in {s["page_id"] for s in sources}  # 不会泄露无权查看的内容
    assert "".join(e.get("content", "") for e in events[1:]) == "出差补贴为每天 300 元 [1]"
    system = llm["messages"][0]["content"]
    assert "[1] 《出差费用标准》" in system and "800" not in system

    # 页面所有者能检索到私人页面；也可以限定范围
    mine = (await member.post("/api/ai/ask", json={"question": "高管补贴", "stream": False})).json()
    assert secret in {s["page_id"] for s in mine["sources"]} and mine["answer"].endswith("[1]")
    scoped = (await member.post("/api/ai/ask", json={"question": "补贴", "page_id": pid, "stream": False})).json()
    assert {s["page_id"] for s in scoped["sources"]} == {pid}


async def test_ask_no_sources_and_disabled(member, monkeypatch, vectors, llm):
    resp = await member.post("/api/ai/ask", json={"question": "火星基地的预算？", "stream": False})
    assert resp.json() == {"answer": resp.json()["answer"], "sources": []} and "没有找到" in resp.json()["answer"]
    assert "messages" not in llm  # 没有资料时不调用大模型
    monkeypatch.setattr(get_settings(), "ai_enabled", False)
    assert (await member.post("/api/ai/ask", json={"question": "x"})).status_code == 503


async def test_ask_keyword_only_without_embeddings(member, llm):
    await _doc(member, "值班表", "本周值班：张三（周一至周三）、李四（周四至周日）。")
    await _index_all()
    res = (await member.post("/api/ai/ask", json={"question": "谁负责周四值班", "stream": False})).json()
    assert res["sources"] and res["sources"][0]["title"] == "值班表" and res["sources"][0]["match"] == ["keyword"]


async def test_followup_question_uses_history(member, vectors, llm):
    await _doc(member, "年假规定", "工作满一年享有 5 天年假，满十年 10 天。")
    await _index_all()
    res = (await member.post("/api/ai/ask", json={
        "question": "满十年呢？", "stream": False,
        "history": [{"role": "user", "content": "年假有几天"}, {"role": "assistant", "content": "5 天 [1]"}],
    })).json()
    assert res["sources"][0]["title"] == "年假规定"
    assert [m["role"] for m in llm["messages"]] == ["system", "user", "assistant", "user"]


# ------------------------------------------------------------------ 写作助手


async def test_write_actions(member, llm):
    resp = await member.post("/api/ai/write", json={"action": "polish", "text": "这个方案挺好的我们搞一下", "context": "项目周会"})
    assert resp.status_code == 200
    assert "".join(e.get("content", "") for e in sse(resp.text))
    msgs = llm["messages"]
    assert msgs[0]["role"] == "system" and "写作助手" in msgs[0]["content"]
    assert "项目周会" in msgs[1]["content"] and "润色" in msgs[-1]["content"] and "这个方案挺好的" in msgs[-1]["content"]

    await member.post("/api/ai/write", json={"action": "translate", "text": "你好", "language": "日文"})
    assert "翻译成日文" in llm["messages"][-1]["content"]
    assert (await member.post("/api/ai/write", json={"action": "custom", "text": "x"})).status_code == 400
    await member.post("/api/ai/write", json={"action": "custom", "text": "x", "instruction": "改成表格"})
    assert llm["messages"][-1]["content"].startswith("改成表格")
    assert (await member.post("/api/ai/write", json={"action": "hack", "text": "x"})).status_code == 422
    caps = (await member.get("/api/ai/capabilities")).json()
    assert caps["chat"] is True and "continue" in caps["actions"]


async def test_dimension_mismatch_is_reported(member, monkeypatch, vectors):
    monkeypatch.setattr(semantic, "transport", httpx.MockTransport(
        lambda r: httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 8}]})))
    await _doc(member, "x", "内容")
    async with SessionLocal() as session:
        await semantic.sweep(session)
        await session.commit()
    await worker.run_pending()
    async with SessionLocal() as session:
        job = (await session.execute(select(Job).where(Job.type == "index.page"))).scalars().first()
        assert job.status == "queued" and "EMBEDDING_DIM" in job.last_error
        assert await session.scalar(select(func.count()).select_from(Chunk)) == 0
