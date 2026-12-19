import asyncio
import uuid

from pycrdt import (
    Awareness,
    Doc,
    XmlElement,
    XmlFragment,
    XmlText,
    YMessageType,
    create_awareness_message,
    create_sync_message,
    create_update_message,
    handle_sync_message,
    read_message,
)

from app.collab import Connection, Room, RoomManager, authorize, load_state, page_id_from_path, save_state
from app.security import create_token
from app.ydoc_utils import doc_from_state, extract_text


def _sample_doc() -> Doc:
    doc = Doc()
    frag = doc.get("default", type=XmlFragment)
    h = frag.children.append(XmlElement("heading", {"level": "1"}))
    h.children.append(XmlText("项目计划"))
    p = frag.children.append(XmlElement("paragraph"))
    t = p.children.append(XmlText("目标："))
    t.insert(len("目标：".encode()), "上线", {"bold": {}})  # pycrdt 的偏移量按 UTF-8 字节计
    lst = frag.children.append(XmlElement("bulletList"))
    item = lst.children.append(XmlElement("listItem"))
    ip = item.children.append(XmlElement("paragraph"))
    ip.children.append(XmlText("第一项"))
    return doc


def _add_paragraph(doc: Doc, text: str) -> None:
    frag = doc.get("default", type=XmlFragment)
    p = frag.children.append(XmlElement("paragraph"))
    p.children.append(XmlText(text))


class FakeClient:
    """模拟一个 y-websocket 客户端：自己的 Doc + 服务端发给它的消息队列。"""

    def __init__(self, room: Room):
        self.doc = Doc()
        self.conn = Connection()
        self.room = room
        self._sub = self.doc.observe(self._on_local_update)
        self._applying = False

    def _on_local_update(self, event) -> None:
        if not self._applying:
            self.room.handle(self.conn, create_update_message(event.update))

    def connect(self) -> None:
        self.room.join(self.conn)
        self.pump()
        self.room.handle(self.conn, create_sync_message(self.doc))  # 客户端的 STEP1
        self.pump()

    def pump(self) -> list[bytes]:
        """处理服务端发来的所有消息（与浏览器端 y-websocket 行为一致）。"""
        received = []
        while not self.conn.queue.empty():
            batch, _ = self.conn.take_batch(self.conn.queue.get_nowait())
            for msg in batch:
                received.append(msg)
                if msg[0] == YMessageType.SYNC:
                    self._applying = True
                    try:
                        reply = handle_sync_message(msg[1:], self.doc)
                    finally:
                        self._applying = False
                    if reply is not None:
                        self.room.handle(self.conn, reply)
        return received


def test_extract_text_strips_formatting():
    assert extract_text(_sample_doc()) == "项目计划\n目标：上线\n第一项"


def test_page_id_from_path():
    pid = uuid.uuid4()
    assert page_id_from_path(f"/collab/{pid}") == pid
    assert page_id_from_path("/collab/not-a-uuid") is None


def test_two_clients_converge_and_server_holds_state():
    room = Room(uuid.uuid4(), _sample_doc())
    a, b = FakeClient(room), FakeClient(room)
    a.connect()
    b.connect()
    assert extract_text(a.doc) == extract_text(b.doc) == "项目计划\n目标：上线\n第一项"

    _add_paragraph(a.doc, "甲写的")
    _add_paragraph(b.doc, "乙写的")
    a.pump()
    b.pump()
    for doc in (a.doc, b.doc, room.doc):
        text = extract_text(doc)
        assert "甲写的" in text and "乙写的" in text
    assert room.dirty


def test_updates_are_not_echoed_and_are_merged():
    room = Room(uuid.uuid4(), Doc())
    a, b = FakeClient(room), FakeClient(room)
    a.connect()
    b.connect()
    for i in range(20):
        _add_paragraph(a.doc, f"第{i}段")
    assert a.pump() == []  # 不回发给发送者
    received = b.pump()
    assert len(received) == 1  # 20 条更新合并为 1 帧
    assert extract_text(b.doc).count("段") == 20


def test_offline_edits_sync_on_connect():
    room = Room(uuid.uuid4(), Doc())
    online = FakeClient(room)
    online.connect()
    offline = FakeClient(room)
    _add_paragraph(offline.doc, "离线时写的")  # 还没连上，本地更新不会发出
    offline.room = room
    offline.conn = Connection()
    offline.connect()
    online.pump()
    assert "离线时写的" in extract_text(room.doc)
    assert "离线时写的" in extract_text(online.doc)


def test_awareness_relay_and_cleanup():
    room = Room(uuid.uuid4(), Doc())
    a, b = FakeClient(room), FakeClient(room)
    a.connect()
    b.connect()
    aw = Awareness(a.doc)
    aw.set_local_state({"user": {"name": "甲"}})
    room.handle(a.conn, create_awareness_message(aw.encode_awareness_update([a.doc.client_id])))
    assert any(m[0] == YMessageType.AWARENESS for m in b.pump())
    assert any(m[0] == YMessageType.AWARENESS for m in a.pump())  # 回发给自己，用于保活

    # 新加入的人能立即看到已在线的人
    c = FakeClient(room)
    room.join(c.conn)
    assert any(m[0] == YMessageType.AWARENESS for m in c.pump())

    # 甲离开后，其他人收到移除光标的消息
    room.leave(a.conn)
    msgs = [m for m in b.pump() if m[0] == YMessageType.AWARENESS]
    assert msgs
    peer = Awareness(Doc())
    peer.apply_awareness_update(read_message(msgs[-1][1:]), None)
    assert a.doc.client_id not in peer.states
    assert a.doc.client_id not in room.awareness.states


def test_slow_client_is_disconnected(monkeypatch):
    import app.collab as collab

    monkeypatch.setattr(collab, "MAX_QUEUE", 5)
    room = Room(uuid.uuid4(), Doc())
    fast, slow = FakeClient(room), FakeClient(room)
    fast.connect()
    slow.connect()
    for i in range(10):
        _add_paragraph(fast.doc, str(i))
    assert slow.conn.closed
    assert not fast.conn.closed


async def test_save_and_load_roundtrip(member):
    page = (await member.post("/api/pages", json={"title": "协同"})).json()
    pid = uuid.UUID(page["id"])
    await save_state(pid, _sample_doc())

    restored = doc_from_state(await load_state(pid))
    assert extract_text(restored) == "项目计划\n目标：上线\n第一项"
    hits = (await member.get("/api/search", params={"q": "第一项"})).json()
    assert hits[0]["id"] == page["id"]
    assert "第一项" in hits[0]["snippet"]


async def test_manager_loads_flushes_and_releases(member):
    page = (await member.post("/api/pages", json={"title": "房间"})).json()
    pid = uuid.UUID(page["id"])
    await save_state(pid, _sample_doc())

    manager = RoomManager()
    room, again = await asyncio.gather(manager.acquire(pid), manager.acquire(pid))
    assert room is again  # 并发进入同一房间只加载一次
    assert extract_text(room.doc) == "项目计划\n目标：上线\n第一项"

    client = FakeClient(room)
    client.connect()
    _add_paragraph(client.doc, "新增内容")
    room.leave(client.conn)
    await manager.release(room)  # 最后一个人离开：写回并回收
    assert pid not in manager.rooms
    assert "新增内容" in extract_text(doc_from_state(await load_state(pid)))


async def test_authorize(member):
    page = (await member.post("/api/pages", json={"title": "鉴权"})).json()
    me = (await member.get("/api/auth/me")).json()
    token = create_token(uuid.UUID(me["id"]))
    scope = {"path": f"/collab/{page['id']}", "query_string": f"token={token}".encode(), "headers": []}
    assert await authorize(scope) == (uuid.UUID(me["id"]), "edit")
    assert await authorize({**scope, "query_string": b"token=bad"}) is None
    cookie_scope = {**scope, "query_string": b"", "headers": [(b"cookie", f"weimian_token={token}".encode())]}
    assert await authorize(cookie_scope) == (uuid.UUID(me["id"]), "edit")

    await member.delete(f"/api/pages/{page['id']}")
    assert await authorize(scope) is None
