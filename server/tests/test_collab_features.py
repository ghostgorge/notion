"""评论、历史版本、模板、导入导出文档、协同服务内部接口与只读连接。"""

import uuid

from helpers import user_id

from app import collab
from app.collab import Connection, Room
from app.content import doc_to_json, markdown_to_json
from app.db import SessionLocal
from app.models import PageContent
from app.security import create_token
from app.ydoc_utils import doc_from_state, extract_text


async def _text(page_id: str) -> str:
    async with SessionLocal() as session:
        content = await session.get(PageContent, uuid.UUID(page_id))
        return extract_text(doc_from_state(content.ydoc)) if content and content.ydoc else ""


async def test_comments_and_notifications(member, other):
    page = (await member.post("/api/pages", json={"title": "评审稿"})).json()
    oid = await user_id(other)
    root = (await member.post(f"/api/pages/{page['id']}/comments", json={"body": "请看一下第二节", "mentions": [oid]})).json()
    note = (await other.get("/api/notifications")).json()[0]
    assert note["type"] == "mention" and note["body"] == "请看一下第二节"

    reply = (await other.post(f"/api/pages/{page['id']}/comments", json={"body": "已修改", "parent_id": root["id"]})).json()
    assert reply["parent_id"] == root["id"]
    assert (await member.get("/api/notifications")).json()[0]["type"] == "reply"

    assert (await other.patch(f"/api/comments/{root['id']}", json={"body": "篡改"})).status_code == 403
    resolved = (await other.patch(f"/api/comments/{root['id']}", json={"resolved": True})).json()
    assert resolved["resolved_at"] is not None
    assert (await other.delete(f"/api/comments/{root['id']}")).status_code == 403
    await member.delete(f"/api/comments/{root['id']}")
    assert (await member.get(f"/api/pages/{page['id']}/comments")).json() == []


async def test_viewer_cannot_comment(member, other):
    page = (await member.post("/api/pages", json={"title": "公告", "private": True})).json()
    oid = await user_id(other)
    await member.put(f"/api/pages/{page['id']}/sharing", json={"mode": "custom", "entries": [{"subject_type": "user", "subject_id": oid, "level": "view"}]})
    assert (await other.post(f"/api/pages/{page['id']}/comments", json={"body": "hi"})).status_code == 403
    await member.put(f"/api/pages/{page['id']}/sharing", json={"mode": "custom", "entries": [{"subject_type": "user", "subject_id": oid, "level": "comment"}]})
    assert (await other.post(f"/api/pages/{page['id']}/comments", json={"body": "hi"})).status_code == 201


async def test_create_with_markdown_and_export(member):
    md = "# 忽略\n\n## 背景\n\n这是**重点**内容。\n\n- [x] 已完成\n- [ ] 未完成\n\n| 列1 | 列2 |\n|---|---|\n| a | b |\n"
    page = (await member.post("/api/pages", json={"title": "接口创建", "markdown": md})).json()
    assert "这是重点内容。" in await _text(page["id"])
    out = (await member.get(f"/api/pages/{page['id']}/export", params={"format": "md"})).text
    assert out.startswith("# 接口创建")
    assert "**重点**" in out and "- [x] 已完成" in out and "| a | b |" in out
    html = (await member.get(f"/api/pages/{page['id']}/export", params={"format": "html"})).text
    assert "<strong>重点</strong>" in html and "<table>" in html
    docx = await member.get(f"/api/pages/{page['id']}/export", params={"format": "docx"})
    assert docx.content[:2] == b"PK"

    # 导出的 Word 再导入，标题与正文保留
    back = await member.post("/api/import", files={"file": ("接口创建.docx", docx.content, "application/octet-stream")})
    assert back.status_code == 201, back.text
    assert back.json()["title"] == "接口创建"
    assert "这是重点内容。" in await _text(back.json()["id"])


async def test_import_markdown_and_html(member):
    resp = await member.post("/api/import", files={"file": ("笔记.md", "# 周会\n\n内容一\n".encode(), "text/markdown")})
    assert resp.json()["title"] == "周会"
    assert await _text(resp.json()["id"]) == "内容一"
    html = "<html><head><title>网页</title></head><body><p>正文 <b>粗体</b></p><img src='data:image/png;base64,iVBORw0KGgo='></body></html>"
    resp = await member.post("/api/import", files={"file": ("a.html", html.encode(), "text/html")})
    page = resp.json()
    assert page["title"] == "网页"
    async with SessionLocal() as session:
        nodes = doc_to_json(doc_from_state((await session.get(PageContent, uuid.UUID(page["id"]))).ydoc))
    img = [n for n in nodes if n["type"] == "image"][0]
    assert img["attrs"]["src"].startswith("/api/files/")  # 内嵌图片已转存为附件
    assert (await member.get(img["attrs"]["src"])).status_code == 200
    assert (await member.post("/api/import", files={"file": ("a.exe", b"x", "application/x")})).status_code == 400


async def test_templates(member, other):
    tpl = (await member.get("/api/templates")).json()
    keys = {t["key"] for t in tpl["builtin"]}
    assert {"meeting", "weekly", "tasks"} <= keys

    doc = (await member.post("/api/pages", json={"template": "builtin:meeting"})).json()
    assert doc["title"] == "会议纪要"
    assert "待办事项" in await _text(doc["id"])

    board = (await member.post("/api/pages", json={"template": "builtin:tasks", "title": "迭代 1"})).json()
    db = (await member.get(f"/api/databases/{board['id']}")).json()
    assert board["kind"] == "database" and len(db["rows"]) == 3
    assert [v["type"] for v in db["views"]] == ["board", "table", "calendar"]

    # 自定义模板：把页面标记为模板后，其他人可以基于它新建
    await member.patch(f"/api/pages/{doc['id']}", json={"is_template": True})
    custom = (await other.get("/api/templates")).json()["custom"]
    assert [c["id"] for c in custom] == [doc["id"]]
    copy = (await other.post("/api/pages", json={"template": doc["id"], "title": "周一例会"})).json()
    assert copy["title"] == "周一例会" and "待办事项" in await _text(copy["id"])

    copy_db = (await other.post("/api/pages", json={"template": board["id"]})).json()
    assert len((await other.get(f"/api/databases/{copy_db['id']}")).json()["rows"]) == 3
    assert (await member.post("/api/pages", json={"template": "builtin:nope"})).status_code == 404


async def test_versions_manual_and_restore(member):
    page = (await member.post("/api/pages", json={"title": "版本", "markdown": "第一版"})).json()
    v1 = (await member.post(f"/api/pages/{page['id']}/versions")).json()
    assert v1["kind"] == "manual"
    # 修改内容（通过协同服务内部接口追加，模拟编辑）
    from app import collab_client

    async with SessionLocal() as session:
        await collab_client.write_content(session, uuid.UUID(page["id"]), markdown_to_json("第二版"), replace=True)
    assert await _text(page["id"]) == "第二版"

    versions = (await member.get(f"/api/pages/{page['id']}/versions")).json()
    preview = (await member.get(f"/api/versions/{versions[0]['id']}")).json()
    assert "第一版" in preview["html"]
    backup = (await member.post(f"/api/versions/{v1['id']}/restore")).json()
    assert backup["kind"] == "restore"
    assert await _text(page["id"]) == "第一版"
    kinds = [v["kind"] for v in (await member.get(f"/api/pages/{page['id']}/versions")).json()]
    assert kinds == ["restore", "manual"]


async def test_internal_endpoints_update_live_room(member):
    """房间在内存中时，服务端改写内容会实时推送给在线的人。"""
    page = (await member.post("/api/pages", json={"title": "实时", "markdown": "原内容"})).json()
    pid = uuid.UUID(page["id"])
    room = await collab.app.manager.acquire(pid)
    conn = Connection()
    room.conns.add(conn)
    try:
        async with SessionLocal() as session:
            from app import collab_client

            await collab_client.write_content(session, pid, markdown_to_json("追加一段"), replace=False)
        assert extract_text(room.doc) == "原内容\n追加一段"
        assert conn.queue.qsize() == 1  # 收到一条增量更新
        assert await _text(page["id"]) == "原内容\n追加一段"  # 已写回数据库
    finally:
        room.conns.discard(conn)
        await collab.app.manager.release(room)

    import httpx

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=collab.app), base_url="http://collab") as c:
        resp = await c.post(f"/internal/pages/{pid}/flush", headers={"X-Internal-Token": "bad"})
        assert resp.status_code == 403


async def test_readonly_connection_ignored_and_auto_snapshot(member, other):
    page = (await member.post("/api/pages", json={"title": "只读", "private": True})).json()
    oid = await user_id(other)
    await member.put(f"/api/pages/{page['id']}/sharing", json={"mode": "custom", "entries": [{"subject_type": "user", "subject_id": oid, "level": "view"}]})
    token = create_token(uuid.UUID(oid))
    auth = await collab.authorize({"path": f"/collab/{page['id']}", "query_string": f"token={token}".encode(), "headers": []})
    assert auth == (uuid.UUID(oid), "view")

    from pycrdt import Doc, XmlElement, XmlFragment, XmlText, create_update_message

    pid = uuid.UUID(page["id"])
    room = Room(pid, Doc())
    reader = Connection(uuid.UUID(oid), readonly=True)
    room.conns.add(reader)
    client = Doc()
    frag = client.get("default", type=XmlFragment)
    p = frag.children.append(XmlElement("paragraph"))
    p.children.append(XmlText("偷偷修改"))
    room.handle(reader, create_update_message(client.get_update()))
    assert extract_text(room.doc) == "" and not room.dirty

    writer = Connection(uuid.UUID(await user_id(member)))
    room.conns.add(writer)
    room.handle(writer, create_update_message(client.get_update()))
    assert extract_text(room.doc) == "偷偷修改" and room.unsnapshotted

    manager = collab.RoomManager()
    manager.rooms[pid] = room
    room.conns.clear()
    await manager.release(room)  # 所有人离开：保存内容并自动存一个版本
    versions = (await member.get(f"/api/pages/{page['id']}/versions")).json()
    assert [v["kind"] for v in versions] == ["auto"]
    assert versions[0]["created_by"] == await user_id(member)
