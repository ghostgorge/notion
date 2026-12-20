"""实时协同服务（独立进程，单实例）。

协议与 Yjs 官方的 y-websocket 完全兼容，前端用 y-websocket 的 WebsocketProvider 连接：
    ws(s)://<host>/collab/<page_id>?token=<登录令牌>

设计要点（面向约 100 人同时编辑）：
  * 每个页面一个房间，Yjs 文档常驻内存；所有人离开后写回数据库并回收房间。
  * 每个连接一个发送队列 + 一个发送协程。广播只是往队列里放消息，不会因为某个慢客户端拖慢整个房间。
  * 发送前把队列中连续的文档更新合并成一条（Yjs merge_updates），客户端越忙，合并越多，帧数越少。
  * 队列积压超过上限的客户端会被断开（它会自动重连并重新同步），保护服务端内存。
  * 文档更新不回发给发送者；在线状态（光标）消息会回发，y-websocket 客户端依赖它判断连接是否存活。
  * 修改过的文档每 COLLAB_FLUSH_INTERVAL 秒写回 PostgreSQL，同时更新抽取的纯文本（搜索、AI 用）。
  * 只有「可查看 / 可评论」权限的连接为只读：服务端忽略它发来的文档修改。
  * 编辑过程中每 SNAPSHOT_INTERVAL 秒、以及所有人离开时自动保存一个历史版本。
  * 内部接口 POST /internal/pages/<id>/flush|replace|append 供接口服务调用（HMAC 令牌校验），
    用于导出前取得最新内容、恢复历史版本、开放接口写入内容；改动会实时推送给正在编辑的人。

启动：uvicorn app.collab:app --host 0.0.0.0 --port 8001 --workers 1
"""

import asyncio
import hmac
import json
import logging
import time
import uuid
from datetime import UTC, datetime
from urllib.parse import parse_qs

from pycrdt import (
    Awareness,
    Doc,
    YMessageType,
    YSyncMessageType,
    create_awareness_message,
    create_sync_message,
    create_update_message,
    handle_sync_message,
    merge_updates,
    read_message,
)
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from . import events, links, logs, semantic
from .collab_client import internal_token
from .config import get_settings
from .content import write_json
from .db import SessionLocal, engine
from .models import Page, PageContent, User
from .permissions import at_least, page_level, subject_for
from .security import COOKIE_NAME, decode_claims, token_valid_for
from .versions import snapshot
from .ydoc_utils import doc_from_state, extract_text

log = logging.getLogger("weimian.collab")
logs.setup(get_settings().log_format)

MAX_QUEUE = 2000  # 单个连接允许积压的消息数
SESSION_CHECK_SECONDS = 30  # 复核已建立连接的会话是否仍然有效
BATCH = 256  # 发送协程一次最多取出的消息数
SNAPSHOT_INTERVAL = 600  # 编辑过程中自动保存历史版本的间隔（秒）
_SYNC = YMessageType.SYNC
_AWARENESS = YMessageType.AWARENESS
_QUERY_AWARENESS = 3
_STEP1 = YSyncMessageType.SYNC_STEP1
_UPDATE_PREFIX = bytes([_SYNC, YSyncMessageType.SYNC_UPDATE])


def page_id_from_path(path: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(path.rstrip("/").rsplit("/", 1)[-1])
    except ValueError:
        return None


# ---------------------------------------------------------------- 持久化


async def load_state(page_id: uuid.UUID) -> bytes | None:
    async with SessionLocal() as session:
        content = await session.get(PageContent, page_id)
        return content.ydoc if content else None


async def save_state(page_id: uuid.UUID, doc: Doc) -> None:
    state = doc.get_update()
    body = extract_text(doc)
    now = datetime.now(UTC)
    async with SessionLocal() as session:
        stmt = insert(PageContent).values(page_id=page_id, ydoc=state, text=body, updated_at=now)
        stmt = stmt.on_conflict_do_update(
            index_elements=[PageContent.page_id], set_={"ydoc": state, "text": body, "updated_at": now}
        )
        await session.execute(stmt)
        await session.execute(update(Page).where(Page.id == page_id).values(updated_at=now))
        await links.sync_doc(session, page_id, doc)  # 双向链接与标签
        await session.commit()


async def save_snapshot(page_id: uuid.UUID, doc: Doc, user_id: uuid.UUID | None) -> None:
    async with SessionLocal() as session:
        await snapshot(session, page_id, doc.get_update(), kind="auto", user_id=user_id)
        # 正文变化的 Webhook 事件按快照的节奏（编辑结束或每 10 分钟）发送，而不是每次按键
        page = await session.get(Page, page_id)
        if page is not None and page.deleted_at is None:
            actor = await session.get(User, user_id) if user_id else None
            event = "row.updated" if page.kind == "row" else "page.updated"
            await events.emit(session, event, page_id=page_id, actor=actor,
                              data={**events.page_payload(page), "changed": ["content"]})
            await semantic.schedule_page(session, page_id)
        await session.commit()


# ---------------------------------------------------------------- 连接与房间


class Connection:
    """一个 WebSocket 连接。push() 只入队，真正的发送由 writer() 协程完成。"""

    def __init__(self, user_id: uuid.UUID | None = None, readonly: bool = False, token_version: int = 0):
        self.user_id = user_id
        self.readonly = readonly
        self.token_version = token_version
        self.queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self.closed = False
        self.awareness_ids: set[int] = set()

    def push(self, message: bytes) -> None:
        if self.closed:
            return
        if self.queue.qsize() >= MAX_QUEUE:
            log.warning("连接积压过多，断开（用户 %s）", self.user_id)
            self.close()
            return
        self.queue.put_nowait(message)

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.queue.put_nowait(None)  # 通知发送协程退出

    def take_batch(self, first: bytes | None) -> tuple[list[bytes], bool]:
        """取出一批待发消息，并把连续的文档更新合并为一条。返回 (消息列表, 是否应关闭)。"""
        items = [first]
        while len(items) < BATCH and not self.queue.empty():
            items.append(self.queue.get_nowait())
        out: list[bytes] = []
        pending: list[bytes] = []

        def flush_updates() -> None:
            if len(pending) == 1:
                out.append(create_update_message(pending[0]))
            elif pending:
                out.append(create_update_message(merge_updates(*pending)))
            pending.clear()

        stop = False
        for item in items:
            if item is None:
                stop = True
                break
            if item[:2] == _UPDATE_PREFIX:
                pending.append(read_message(item[2:]))
            else:
                flush_updates()
                out.append(item)
        flush_updates()
        return out, stop

    async def writer(self, send) -> None:
        try:
            while True:
                first = await self.queue.get()
                batch, stop = self.take_batch(first)
                for message in batch:
                    await send({"type": "websocket.send", "bytes": message})
                if stop:
                    await send({"type": "websocket.close", "code": 1013})
                    return
        except Exception:  # 客户端已断开
            self.closed = True


class Room:
    def __init__(self, page_id: uuid.UUID, doc: Doc):
        self.page_id = page_id
        self.doc = doc
        self.awareness = Awareness(doc)
        self.awareness.observe(self._on_awareness)
        self.conns: set[Connection] = set()
        self.dirty = False
        # 历史版本：自上次保存版本以来是否有修改、最后修改人
        self.unsnapshotted = False
        self.last_snapshot = time.monotonic()
        self.last_editor: uuid.UUID | None = None

    def _on_awareness(self, topic: str, changes) -> None:
        if topic != "update":
            return
        diff, origin = changes
        if isinstance(origin, Connection):
            origin.awareness_ids.update(diff.get("added", []))
            origin.awareness_ids.update(diff.get("updated", []))
            origin.awareness_ids.difference_update(diff.get("removed", []))

    def broadcast(self, message: bytes, exclude: Connection | None = None) -> None:
        for conn in self.conns:
            if conn is not exclude:
                conn.push(message)

    def join(self, conn: Connection) -> None:
        self.conns.add(conn)
        conn.push(create_sync_message(self.doc))  # 请客户端发来它有而服务端没有的内容
        states = list(self.awareness.states.keys())
        if states:
            conn.push(create_awareness_message(self.awareness.encode_awareness_update(states)))

    def leave(self, conn: Connection) -> None:
        self.conns.discard(conn)
        conn.close()
        ids = [i for i in conn.awareness_ids if i in self.awareness.states]
        if ids:
            # 通知其他人移除这个连接的光标
            self.awareness.remove_awareness_states(ids, None)
            self.broadcast(create_awareness_message(self.awareness.encode_awareness_update(ids)))

    def handle(self, conn: Connection, message: bytes) -> None:
        if not message:
            return
        kind = message[0]
        if kind == _SYNC and len(message) > 1:
            if message[1] == _STEP1:
                reply = handle_sync_message(message[1:], self.doc)
                if reply is not None:
                    conn.push(reply)
                return
            # SYNC_STEP2 或 SYNC_UPDATE：载荷都是一个 Yjs 更新
            if conn.readonly:
                return  # 只读连接：忽略修改
            data = read_message(message[2:])
            self.doc.apply_update(data)
            if len(data) > 2:  # 空更新（b"\x00\x00"）无需广播
                self.dirty = True
                self.unsnapshotted = True
                self.last_editor = conn.user_id
                self.broadcast(create_update_message(data), exclude=conn)
        elif kind == _AWARENESS:
            self.awareness.apply_awareness_update(read_message(message[1:]), conn)
            self.broadcast(message)  # 包括发送者：客户端靠收到消息来判断连接存活
        elif kind == _QUERY_AWARENESS:
            states = list(self.awareness.states.keys())
            conn.push(create_awareness_message(self.awareness.encode_awareness_update(states)))


    def apply_local(self, nodes: list[dict], replace: bool) -> None:
        """服务端改写内容（恢复版本、开放接口写入），把产生的增量推送给所有在线的人。"""
        before = self.doc.get_state()
        write_json(self.doc, nodes, replace=replace)
        diff = self.doc.get_update(before)
        self.dirty = True
        self.unsnapshotted = True
        self.broadcast(create_update_message(diff))


class RoomManager:
    def __init__(self) -> None:
        self.rooms: dict[uuid.UUID, Room] = {}
        self._locks: dict[uuid.UUID, asyncio.Lock] = {}

    def _lock(self, page_id: uuid.UUID) -> asyncio.Lock:
        return self._locks.setdefault(page_id, asyncio.Lock())

    async def acquire(self, page_id: uuid.UUID) -> Room:
        async with self._lock(page_id):
            room = self.rooms.get(page_id)
            if room is None:
                room = Room(page_id, doc_from_state(await load_state(page_id)))
                self.rooms[page_id] = room
            return room

    async def release(self, room: Room) -> None:
        async with self._lock(room.page_id):
            if room.conns:
                return
            await self.flush(room)
            await self.snapshot(room)
            if not room.conns and self.rooms.get(room.page_id) is room:
                del self.rooms[room.page_id]
                self._locks.pop(room.page_id, None)

    async def flush(self, room: Room) -> None:
        if not room.dirty:
            return
        room.dirty = False
        try:
            await save_state(room.page_id, room.doc)
        except Exception:
            room.dirty = True  # 下一轮重试
            log.exception("保存页面 %s 失败", room.page_id)

    async def snapshot(self, room: Room) -> None:
        if not room.unsnapshotted:
            return
        room.unsnapshotted = False
        room.last_snapshot = time.monotonic()
        try:
            await save_snapshot(room.page_id, room.doc, room.last_editor)
        except Exception:
            log.exception("保存页面 %s 的历史版本失败", room.page_id)

    async def flush_all(self) -> None:
        now = time.monotonic()
        for room in list(self.rooms.values()):
            await self.flush(room)
            if room.unsnapshotted and now - room.last_snapshot >= SNAPSHOT_INTERVAL:
                await self.snapshot(room)

    async def write(self, page_id: uuid.UUID, nodes: list[dict], replace: bool) -> None:
        """改写页面内容：房间在内存中则实时推送，否则直接改数据库。"""
        async with self._lock(page_id):
            room = self.rooms.get(page_id)
            if room is None:
                doc = doc_from_state(await load_state(page_id))
                write_json(doc, nodes, replace=replace)
                await save_state(page_id, doc)
                return
        room.apply_local(nodes, replace)
        await self.flush(room)

    async def flush_page(self, page_id: uuid.UUID) -> None:
        room = self.rooms.get(page_id)
        if room is not None:
            await self.flush(room)

    @property
    def connections(self) -> int:
        return sum(len(r.conns) for r in self.rooms.values())

    @property
    def queued(self) -> int:
        return sum(c.queue.qsize() for r in self.rooms.values() for c in r.conns)


# ---------------------------------------------------------------- 鉴权与 ASGI 入口


def _token_from_scope(scope: dict) -> str | None:
    query = parse_qs(scope.get("query_string", b"").decode())
    token = (query.get("token") or [None])[0]
    if token:
        return token
    for key, value in scope.get("headers", []):
        if key == b"cookie":
            for part in value.decode().split(";"):
                k, _, v = part.strip().partition("=")
                if k == COOKIE_NAME:
                    return v
    return None


async def authorize(scope: dict) -> tuple[uuid.UUID, str] | None:
    """校验登录令牌、页面与权限；通过时返回 (用户 ID, 权限级别)。"""
    token = _token_from_scope(scope)
    claims = decode_claims(token) if token else None
    page_id = page_id_from_path(scope.get("path", ""))
    if claims is None or page_id is None:
        return None
    user_id, version = claims
    async with SessionLocal() as session:
        user = await session.get(User, user_id)
        page = await session.get(Page, page_id)
        if not (token_valid_for(user, version) and page and page.deleted_at is None):
            return None
        level = await page_level(session, await subject_for(session, user), page_id)
        if not at_least(level, "view"):
            return None
        return user_id, level


async def _read_body(receive) -> bytes:
    body = b""
    while True:
        message = await receive()
        body += message.get("body", b"")
        if not message.get("more_body"):
            return body


async def _respond(send, status: int, payload: dict) -> None:
    await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": json.dumps(payload).encode()})


class CollabApp:
    def __init__(self) -> None:
        self.manager = RoomManager()
        self._flusher: asyncio.Task | None = None
        self._sessions: asyncio.Task | None = None

    async def _flush_loop(self) -> None:
        interval = get_settings().collab_flush_interval
        while True:
            await asyncio.sleep(interval)
            await self.manager.flush_all()

    async def _session_loop(self) -> None:
        """定期复核已建立的连接：账号被停用、修改密码或被强制下线后，断开其协同连接。"""
        while True:
            await asyncio.sleep(SESSION_CHECK_SECONDS)
            try:
                await self.revoke_stale_sessions()
            except Exception:  # noqa: BLE001  数据库暂时不可用时下次再查
                log.warning("会话复核失败", exc_info=True)

    async def revoke_stale_sessions(self) -> int:
        conns = [c for r in self.manager.rooms.values() for c in r.conns if c.user_id and not c.closed]
        if not conns:
            return 0
        async with SessionLocal() as session:
            rows = await session.execute(
                select(User.id, User.token_version, User.is_active).where(User.id.in_({c.user_id for c in conns}))
            )
            valid = {uid: (ver or 0) for uid, ver, active in rows if active}
        closed = 0
        for c in conns:
            if valid.get(c.user_id) != c.token_version:
                c.close()
                closed += 1
        if closed:
            log.info("已断开 %s 个失效会话的协同连接", closed)
        return closed

    async def serve(self, scope, receive, send) -> None:
        message = await receive()
        if message["type"] != "websocket.connect":
            return
        auth = await authorize(scope)
        if auth is None:
            await send({"type": "websocket.close", "code": 4401})
            return
        user_id, level = auth
        await send({"type": "websocket.accept"})

        room = await self.manager.acquire(page_id_from_path(scope["path"]))
        claims = decode_claims(_token_from_scope(scope) or "")
        conn = Connection(user_id, readonly=not at_least(level, "edit"), token_version=claims[1] if claims else 0)
        writer = asyncio.create_task(conn.writer(send))
        room.join(conn)
        try:
            while not conn.closed:
                message = await receive()
                if message["type"] == "websocket.disconnect":
                    break
                data = message.get("bytes")
                if data:
                    try:
                        room.handle(conn, data)
                    except Exception:
                        log.warning("收到无法解析的消息，断开连接（用户 %s）", user_id, exc_info=True)
                        break
        finally:
            room.leave(conn)
            writer.cancel()
            await self.manager.release(room)

    async def internal(self, scope, receive, send) -> None:
        """内部接口：POST /internal/pages/<page_id>/<flush|replace|append>。"""
        headers = dict(scope.get("headers", []))
        token = headers.get(b"x-internal-token", b"").decode()
        if not hmac.compare_digest(token, internal_token()):
            await _respond(send, 403, {"error": "forbidden"})
            return
        parts = scope["path"].strip("/").split("/")
        if scope.get("method") != "POST" or len(parts) != 4 or parts[1] != "pages":
            await _respond(send, 404, {"error": "not found"})
            return
        try:
            page_id = uuid.UUID(parts[2])
        except ValueError:
            await _respond(send, 400, {"error": "bad page id"})
            return
        action = parts[3]
        body = await _read_body(receive)
        try:
            if action == "flush":
                await self.manager.flush_page(page_id)
            elif action in ("replace", "append"):
                nodes = json.loads(body or b"{}").get("nodes") or []
                await self.manager.write(page_id, nodes, replace=action == "replace")
            else:
                await _respond(send, 404, {"error": "unknown action"})
                return
        except Exception as exc:  # noqa: BLE001
            log.exception("内部接口 %s 失败", action)
            await _respond(send, 500, {"error": str(exc)})
            return
        await _respond(send, 200, {"ok": True})

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            await self.serve(scope, receive, send)
        elif scope["type"] == "http":
            if scope.get("path", "").startswith("/internal/"):
                await self.internal(scope, receive, send)
                return
            if scope.get("path") == "/metrics":
                from . import metrics

                m = self.manager
                lines = (metrics.gauge_lines("weimian_collab_rooms", "正在协同编辑的页面数", [({}, len(m.rooms))])
                         + metrics.gauge_lines("weimian_collab_connections", "协同连接数", [({}, m.connections)])
                         + metrics.gauge_lines("weimian_collab_queued_messages", "待发送的协同消息数", [({}, m.queued)]))
                body = metrics.render(lines)
                await send({"type": "http.response.start", "status": 200,
                            "headers": [(b"content-type", metrics.CONTENT_TYPE.encode())]})
                await send({"type": "http.response.body", "body": body})
                return
            await _respond(send, 200, {
                "status": "ok", "rooms": len(self.manager.rooms),
                "connections": self.manager.connections, "queued": self.manager.queued,
            })
        elif scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    self._flusher = asyncio.create_task(self._flush_loop())
                    self._sessions = asyncio.create_task(self._session_loop())
                    log.info("协同服务已启动")
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    if self._flusher:
                        self._flusher.cancel()
                    if self._sessions:
                        self._sessions.cancel()
                    await self.manager.flush_all()
                    for room in list(self.manager.rooms.values()):
                        await self.manager.snapshot(room)
                    await engine.dispose()
                    log.info("协同服务已停止，所有文档已保存")
                    await send({"type": "lifespan.shutdown.complete"})
                    return


app = CollabApp()
