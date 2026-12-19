"""第三阶段：附件解析、自动化、API 令牌、正文接口、Webhook、LDAP、OIDC、审计日志。"""

import hashlib
import hmac
import io
import json
import shutil
import subprocess
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from helpers import user_id
from sqlalchemy import select

from app import fileproc, sso, worker
from app.config import get_settings
from app.db import SessionLocal
from app.models import AuditLog, Job, Notification

# ------------------------------------------------------------------ 工具


async def _page(client, title="页面") -> str:
    resp = await client.post("/api/pages", json={"title": title})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _upload(client, page_id, name, data: bytes, mime: str) -> dict:
    resp = await client.post("/api/files", files={"file": (name, data, mime)}, data={"page_id": page_id})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _pdf(text: str) -> bytes:
    """手写一个只含一行文字的最小 PDF。"""
    stream = f"BT /F1 24 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def _docx(text: str) -> bytes:
    import docx

    d = docx.Document()
    d.add_paragraph(text)
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "单元格甲"
    t.rows[0].cells[1].text = "单元格乙"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _pptx(text: str) -> bytes:
    from pptx import Presentation

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = text
    slide.placeholders[1].text = "第二行内容"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _image(text: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    im = Image.new("RGB", (900, 160), "white")
    draw = ImageDraw.Draw(im)
    draw.text((30, 40), text, fill="black", font=ImageFont.load_default(size=64))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


# ------------------------------------------------------------------ 附件解析


async def test_file_processing_text_office_pdf(member):
    pid = await _page(member, "资料汇总")
    files = {
        "txt": await _upload(member, pid, "笔记.txt", "季度预算说明：差旅费用".encode("gb18030"), "text/plain"),
        "docx": await _upload(member, pid, "合同.docx", _docx("甲方乙方签署采购合同"),
                              "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        "pptx": await _upload(member, pid, "汇报.pptx", _pptx("年度汇报"),
                              "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
        "pdf": await _upload(member, pid, "report.pdf", _pdf("Quarterly revenue grew strongly this year in every region"), "application/pdf"),
        "bin": await _upload(member, pid, "data.bin", b"\x00\x01", "application/octet-stream"),
    }
    assert files["txt"]["status"] == "pending"
    assert await worker.run_pending() >= 5

    listed = {f["name"]: f for f in (await member.get(f"/api/files/page/{pid}")).json()}
    assert listed["笔记.txt"]["status"] == "done" and listed["笔记.txt"]["text_source"] == "text"
    assert listed["合同.docx"]["status"] == "done"
    assert listed["data.bin"]["status"] == "skipped"
    assert listed["汇报.pptx"]["meta"]["slides"] == 1
    assert listed["report.pdf"]["meta"]["pages"] == 1

    text = (await member.get(f"/api/files/{files['txt']['id']}/text")).json()["text"]
    assert "差旅费用" in text  # GB18030 编码也能正确识别
    docx_text = (await member.get(f"/api/files/{files['docx']['id']}/text")).json()["text"]
    assert "采购合同" in docx_text and "单元格乙" in docx_text
    pptx_text = (await member.get(f"/api/files/{files['pptx']['id']}/text")).json()["text"]
    assert "年度汇报" in pptx_text and "第二行内容" in pptx_text
    pdf_text = (await member.get(f"/api/files/{files['pdf']['id']}/text")).json()["text"]
    assert "Quarterly revenue" in pdf_text

    # 全文搜索覆盖附件文字，并指出命中的附件
    hits = (await member.get("/api/search", params={"q": "采购合同"})).json()
    assert any(h["file_name"] == "合同.docx" and h["id"] == pid and "采购合同" in h["snippet"] for h in hits)


async def test_file_text_follows_page_permission(member, other):
    pid = (await member.post("/api/pages", json={"title": "私人", "private": True})).json()["id"]
    f = await _upload(member, pid, "机密.txt", "内部机密".encode(), "text/plain")
    await worker.run_pending()
    assert (await other.get(f"/api/files/{f['id']}/text")).status_code == 404
    assert (await other.get(f"/api/files/{f['id']}/info")).status_code == 404
    hits = (await other.get("/api/search", params={"q": "内部机密"})).json()
    assert hits == []


@pytest.mark.skipif(not shutil.which("tesseract"), reason="未安装 tesseract")
async def test_image_ocr_and_thumbnail(member):
    pid = await _page(member)
    f = await _upload(member, pid, "scan.png", _image("INVOICE 2026"), "image/png")
    await worker.run_pending()
    info = (await member.get(f"/api/files/{f['id']}/info")).json()
    assert info["status"] == "done" and info["text_source"] == "ocr"
    assert info["meta"]["width"] == 900
    assert info["thumbnail_url"]
    thumb = await member.get(info["thumbnail_url"])
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    text = (await member.get(f"/api/files/{f['id']}/text")).json()["text"]
    assert "INVOICE" in text.upper()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="未安装 ffmpeg")
async def test_audio_transcription(member, monkeypatch, tmp_path):
    wav = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(wav)], check=True)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content
        return httpx.Response(200, json={"text": "这是会议录音的转写结果"})

    s = get_settings()
    monkeypatch.setattr(s, "asr_enabled", True)
    monkeypatch.setattr(s, "asr_base_url", "http://asr.local/v1")
    monkeypatch.setattr(fileproc, "asr_transport", httpx.MockTransport(handler))
    pid = await _page(member)
    f = await _upload(member, pid, "会议.wav", wav.read_bytes(), "audio/wav")
    await worker.run_pending()
    info = (await member.get(f"/api/files/{f['id']}/info")).json()
    assert info["status"] == "done" and info["text_source"] == "asr"
    assert info["meta"]["duration"] == pytest.approx(2, abs=0.2)
    assert seen["url"] == "http://asr.local/v1/audio/transcriptions"
    assert b'name="model"' in seen["body"]
    assert "会议录音" in (await member.get(f"/api/files/{f['id']}/text")).json()["text"]


async def test_failed_processing_retries_then_fails(member, monkeypatch):
    async def boom(session, record):
        raise RuntimeError("解析器崩溃")

    monkeypatch.setattr(fileproc, "process", boom)
    pid = await _page(member)
    f = await _upload(member, pid, "a.txt", b"x", "text/plain")
    await worker.run_pending()
    async with SessionLocal() as session:
        job = (await session.execute(select(Job))).scalar_one()
        assert job.status == "queued" and job.attempts == 1 and "解析器崩溃" in job.last_error
        # 跳过退避等待，直接耗尽重试次数
        for _ in range(2):
            await session.execute(Job.__table__.update().values(run_at=Job.created_at))
            await session.commit()
            await worker.run_pending()
        await session.refresh(job)
        assert job.status == "failed" and job.attempts == 3
    info = (await member.get(f"/api/files/{f['id']}/info")).json()
    assert info["status"] == "failed" and "解析器崩溃" in info["error"]
    monkeypatch.undo()
    resp = await member.post(f"/api/files/{f['id']}/reprocess")
    assert resp.json()["status"] == "pending"
    await worker.run_pending()
    assert (await member.get(f"/api/files/{f['id']}/info")).json()["status"] == "done"


# ------------------------------------------------------------------ 自动化


async def _db(client):
    db = (await client.post("/api/pages", json={"title": "任务", "kind": "database", "private": True})).json()
    full = (await client.get(f"/api/databases/{db['id']}")).json()
    props = {p["name"]: p for p in full["schema"]["properties"]}
    return db["id"], props


async def test_automation_property_changed(member, other):
    db_id, props = await _db(member)
    status, owner, date = props["状态"], props["负责人"], props["日期"]
    done = next(o["id"] for o in status["options"] if o["name"] == "已完成")
    other_id = await user_id(other)
    rule = {
        "name": "完成时记录日期并通知负责人",
        "trigger": {"type": "property_changed", "property": status["id"], "to": done},
        "conditions": [{"property": owner["id"], "op": "not_empty"}],
        "actions": [
            {"type": "set_property", "property": date["id"], "value": "{{today}}"},
            {"type": "notify", "person_property": owner["id"], "message": "「{{title}}」已由{{actor}}完成"},
        ],
    }
    resp = await member.post(f"/api/databases/{db_id}/automations", json=rule)
    assert resp.status_code == 201, resp.text
    rule_id = resp.json()["id"]

    row = (await member.post(f"/api/databases/{db_id}/rows", json={"title": "写周报", "properties": {owner["id"]: [other_id]}})).json()
    await member.patch(f"/api/rows/{row['id']}", json={"properties": {status["id"]: done}})
    await worker.run_pending()

    data = (await member.get(f"/api/databases/{db_id}")).json()
    r = next(x for x in data["rows"] if x["id"] == row["id"])
    assert len(r["properties"][date["id"]]) == 10  # YYYY-MM-DD
    notes = (await other.get("/api/notifications")).json()
    assert any(n["type"] == "automation" and "写周报" in n["body"] and "成员" in n["body"] for n in notes)
    rules = (await member.get(f"/api/databases/{db_id}/automations")).json()
    assert rules[0]["run_count"] == 1 and rules[0]["last_error"] is None

    # 不满足条件（没有负责人）时不执行
    row2 = (await member.post(f"/api/databases/{db_id}/rows", json={"title": "无人认领"})).json()
    await member.patch(f"/api/rows/{row2['id']}", json={"properties": {status["id"]: done}})
    await worker.run_pending()
    data = (await member.get(f"/api/databases/{db_id}")).json()
    r2 = next(x for x in data["rows"] if x["id"] == row2["id"])
    assert not r2["properties"].get(date["id"])

    # 没有编辑权限的人看不到也改不了规则
    assert (await other.delete(f"/api/automations/{rule_id}")).status_code in (403, 404)
    assert (await member.delete(f"/api/automations/{rule_id}")).status_code == 204


async def test_automation_no_loop_and_validation(member):
    db_id, props = await _db(member)
    status = props["状态"]
    doing = next(o["id"] for o in status["options"] if o["name"] == "进行中")
    bad = await member.post(f"/api/databases/{db_id}/automations", json={
        "name": "x", "trigger": {"type": "property_changed", "property": "nope"}, "actions": [{"type": "notify", "users": ["a"]}]})
    assert bad.status_code == 400
    # 新建记录时自动设为「进行中」；该修改本身不会再次触发自动化
    resp = await member.post(f"/api/databases/{db_id}/automations", json={
        "name": "新建即开始", "trigger": {"type": "row_created"},
        "actions": [{"type": "set_property", "property": status["id"], "value": doing}]})
    assert resp.status_code == 201
    await member.post(f"/api/databases/{db_id}/automations", json={
        "name": "状态变化", "trigger": {"type": "property_changed", "property": status["id"]},
        "actions": [{"type": "set_property", "property": "title", "value": "被改名"}]})
    row = (await member.post(f"/api/databases/{db_id}/rows", json={"title": "新任务"})).json()
    await worker.run_pending()
    data = (await member.get(f"/api/databases/{db_id}")).json()
    r = next(x for x in data["rows"] if x["id"] == row["id"])
    assert r["properties"][status["id"]] == doing
    assert r["title"] == "新任务"


# ------------------------------------------------------------------ API 令牌与正文接口


async def test_api_tokens(member, anon):
    resp = await member.post("/api/tokens", json={"name": "只读脚本", "scope": "read"})
    assert resp.status_code == 201
    read = resp.json()
    assert read["token"].startswith("wm_") and read["prefix"] == read["token"][:10]
    write = (await member.post("/api/tokens", json={"name": "同步", "scope": "write", "expires_days": 30})).json()

    pid = await _page(member, "接口页面")
    ro = {"Authorization": f"Bearer {read['token']}"}
    rw = {"Authorization": f"Bearer {write['token']}"}
    assert (await anon.get("/api/pages", headers=ro)).status_code == 200
    resp = await anon.post(f"/api/pages/{pid}/content", headers=ro, json={"content": "x"})
    assert resp.status_code == 403
    # 令牌不能用来创建新令牌或做管理操作
    assert (await anon.post("/api/tokens", headers=rw, json={"name": "y"})).status_code == 403
    assert (await anon.get("/api/tokens", headers=rw)).status_code == 403

    resp = await anon.post(f"/api/pages/{pid}/content", headers=rw, json={"content": "# 标题\n\n- 第一项\n- 第二项"})
    assert resp.status_code == 200, resp.text
    resp = await anon.post(f"/api/pages/{pid}/content", headers=rw, json={"content": "追加的段落", "mode": "append"})
    md = (await anon.get(f"/api/pages/{pid}/content", headers=ro)).json()["content"]
    assert "# 标题" in md and "- 第二项" in md and md.strip().endswith("追加的段落")
    text = (await anon.get(f"/api/pages/{pid}/content", headers=ro, params={"format": "text"})).json()["content"]
    assert "第一项" in text
    await anon.post(f"/api/pages/{pid}/content", headers=rw, json={"content": "<p>全部替换</p>", "format": "html", "mode": "replace"})
    md = (await anon.get(f"/api/pages/{pid}/content", headers=ro)).json()["content"]
    assert md.strip() == "全部替换"

    tokens = (await member.get("/api/tokens")).json()
    assert {t["name"] for t in tokens} == {"只读脚本", "同步"} and "token" not in tokens[0]
    assert (await member.delete(f"/api/tokens/{read['id']}")).status_code == 204
    assert (await anon.get("/api/pages", headers=ro)).status_code == 401
    assert (await anon.get("/api/pages", headers={"Authorization": "Bearer wm_invalid"})).status_code == 401


# ------------------------------------------------------------------ Webhook


async def test_webhooks(admin, member, monkeypatch):
    received = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200, text="ok")

    monkeypatch.setattr(worker, "webhook_transport", httpx.MockTransport(handler))
    assert (await member.post("/api/webhooks", json={"name": "x", "url": "https://h.local", "events": ["page.created"]})).status_code == 403
    assert (await admin.post("/api/webhooks", json={"name": "x", "url": "ftp://host.local", "events": ["page.created"]})).status_code == 400
    assert (await admin.post("/api/webhooks", json={"name": "x", "url": "https://h.local", "events": ["bad"]})).status_code == 400
    hook = (await admin.post("/api/webhooks", json={
        "name": "机器人", "url": "https://hooks.corp.local/weimian", "events": ["page.created", "comment.created", "row.updated"]})).json()
    assert hook["secret"].startswith("whsec_")

    pid = await _page(member, "新的方案")
    await member.post(f"/api/pages/{pid}/comments", json={"body": "请大家评审"})
    await member.patch(f"/api/pages/{pid}", json={"title": "不订阅的事件"})
    await worker.run_pending()
    assert [r.headers["x-weimian-event"] for r in received] == ["page.created", "comment.created"]
    first = received[0]
    expected = "sha256=" + hmac.new(hook["secret"].encode(), first.headers["x-weimian-timestamp"].encode() + b"." + first.content,
                                    hashlib.sha256).hexdigest()
    assert first.headers["x-weimian-signature"] == expected
    body = json.loads(first.content)
    assert body["data"]["title"] == "新的方案" and body["actor"]["email"] == "member@test.local"

    deliveries = (await admin.get(f"/api/webhooks/{hook['id']}/deliveries")).json()
    assert len(deliveries) == 2 and all(d["status"] == "success" for d in deliveries)

    # 接收方报错：进入重试，记录响应
    monkeypatch.setattr(worker, "webhook_transport", httpx.MockTransport(lambda r: httpx.Response(500, text="down")))
    resp = await admin.post(f"/api/webhooks/{hook['id']}/test")
    assert resp.status_code == 201
    await worker.run_pending()
    d = (await admin.get(f"/api/webhooks/{hook['id']}/deliveries")).json()[0]
    assert d["event"] == "ping" and d["status"] == "failed" and d["response_status"] == 500

    # 限定页面范围
    other_root = await _page(member, "别的空间")
    scoped = {"name": "限定", "url": "https://hooks.corp.local/2", "events": ["page.created"], "root_page_id": pid}
    hook2 = (await admin.post("/api/webhooks", json=scoped)).json()
    received.clear()
    monkeypatch.setattr(worker, "webhook_transport", httpx.MockTransport(handler))
    await member.post("/api/pages", json={"title": "子页面", "parent_id": pid})
    await member.post("/api/pages", json={"title": "无关页面", "parent_id": other_root})
    await worker.run_pending()
    urls = sorted(str(r.url) for r in received)
    # 第一个 Webhook 收到三个新页面（含「别的空间」），限定范围的只收到子页面
    assert urls.count("https://hooks.corp.local/2") == 1 and len(urls) == 4
    assert (await admin.delete(f"/api/webhooks/{hook2['id']}")).status_code == 204


async def test_webhook_allowed_prefixes(admin, monkeypatch):
    monkeypatch.setattr(get_settings(), "webhook_allowed_prefixes", "https://hooks.corp.local/")
    ok = await admin.post("/api/webhooks", json={"name": "a", "url": "https://hooks.corp.local/x", "events": ["page.created"]})
    bad = await admin.post("/api/webhooks", json={"name": "b", "url": "http://169.254.169.254/", "events": ["page.created"]})
    assert ok.status_code == 201 and bad.status_code == 400


# ------------------------------------------------------------------ LDAP


@pytest.fixture
def ldap_dir(monkeypatch):
    import ldap3

    server = ldap3.Server("fake-ldap")
    seed = ldap3.Connection(server, client_strategy=ldap3.MOCK_SYNC)
    seed.strategy.add_entry("cn=svc,dc=corp", {"userPassword": "svc-pass", "cn": "svc"})
    seed.strategy.add_entry("uid=zhang,ou=people,dc=corp", {
        "userPassword": "zhang-pass", "uid": "zhang", "mail": "Zhang@corp.local", "displayName": "张三",
        "memberOf": ["cn=研发部,ou=groups,dc=corp", "cn=全体员工,ou=groups,dc=corp"],
    })
    monkeypatch.setattr(sso, "ldap_connection_factory",
                        lambda user, password: ldap3.Connection(server, user=user, password=password, client_strategy=ldap3.MOCK_SYNC))
    s = get_settings()
    for key, value in {"ldap_enabled": True, "ldap_bind_dn": "cn=svc,dc=corp", "ldap_bind_password": "svc-pass",
                       "ldap_base_dn": "dc=corp", "ldap_sync_groups": True}.items():
        monkeypatch.setattr(s, key, value)
    return seed


async def test_ldap_login(ldap_dir, anon, admin):
    assert (await anon.post("/api/auth/login", json={"email": "zhang", "password": "wrong"})).status_code == 400
    assert (await anon.post("/api/auth/login", json={"email": "zhang", "password": ""})).status_code == 400
    resp = await anon.post("/api/auth/login", json={"email": "zhang", "password": "zhang-pass"})
    assert resp.status_code == 200, resp.text
    user = resp.json()["user"]
    assert user["email"] == "zhang@corp.local" and user["name"] == "张三"
    groups = {g["name"]: g for g in (await admin.get("/api/groups")).json()}
    assert user["id"] in groups["研发部"]["member_ids"]
    # 再次用邮箱登录：同一个账号
    again = await anon.post("/api/auth/login", json={"email": "zhang@corp.local", "password": "zhang-pass"})
    assert again.json()["user"]["id"] == user["id"]
    # 本地账号不受影响
    assert (await anon.post("/api/auth/login", json={"email": "member@test.local", "password": "member-pass-123"})).status_code == 200
    # LDAP 账号不能修改本地密码
    client = httpx.AsyncClient(transport=anon._transport, base_url="http://test",
                               headers={"Authorization": f"Bearer {resp.json()['token']}"})
    r = await client.patch("/api/auth/me", json={"old_password": "zhang-pass", "new_password": "another-pass-1"})
    assert r.status_code == 400
    await client.aclose()


async def test_ldap_filter_injection(ldap_dir, anon):
    resp = await anon.post("/api/auth/login", json={"email": "*)(uid=*", "password": "zhang-pass"})
    assert resp.status_code == 400


# ------------------------------------------------------------------ OIDC


async def test_oidc_login(anon, monkeypatch):
    issuer = "https://sso.corp.local/realms/corp"
    state_seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={
                "authorization_endpoint": f"{issuer}/auth", "token_endpoint": f"{issuer}/token", "userinfo_endpoint": f"{issuer}/userinfo"})
        if url == f"{issuer}/token":
            form = parse_qs(request.content.decode())
            state_seen["verifier"] = form["code_verifier"][0]
            assert form["code"] == ["the-code"] and form["client_id"] == ["weimian"]
            return httpx.Response(200, json={"access_token": "at-1", "token_type": "Bearer"})
        if url == f"{issuer}/userinfo":
            assert request.headers["authorization"] == "Bearer at-1"
            return httpx.Response(200, json={"sub": "u-42", "email": "li@corp.local", "name": "李四", "email_verified": True})
        return httpx.Response(404)

    s = get_settings()
    for key, value in {"oidc_enabled": True, "oidc_issuer": issuer, "oidc_client_id": "weimian",
                       "oidc_client_secret": "sec", "public_url": "https://wiki.corp.local"}.items():
        monkeypatch.setattr(s, key, value)
    monkeypatch.setattr(sso, "oidc_transport", httpx.MockTransport(handler))
    monkeypatch.setitem(sso._discovery, "data", None)

    cfg = (await anon.get("/api/config")).json()
    assert cfg["oidc_enabled"] is True
    start = await anon.get("/api/auth/oidc/login", params={"next": "/p/abc"})
    assert start.status_code == 302
    loc = urlparse(start.headers["location"])
    q = parse_qs(loc.query)
    assert loc.path.endswith("/auth") and q["redirect_uri"] == ["https://wiki.corp.local/api/auth/oidc/callback"]
    assert q["code_challenge_method"] == ["S256"]

    # state 不匹配
    bad = await anon.get("/api/auth/oidc/callback", params={"code": "the-code", "state": "forged"})
    assert bad.status_code == 302 and "sso_error" in bad.headers["location"]

    done = await anon.get("/api/auth/oidc/callback", params={"code": "the-code", "state": q["state"][0]})
    assert done.status_code == 302
    location = done.headers["location"]
    assert location.startswith("/sso#token=") and "next=/p/abc" in location
    token = location.split("token=")[1].split("&")[0]
    challenge = q["code_challenge"][0]
    import base64

    assert base64.urlsafe_b64encode(hashlib.sha256(state_seen["verifier"].encode()).digest()).rstrip(b"=").decode() == challenge
    me = (await anon.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})).json()
    assert me["email"] == "li@corp.local" and me["name"] == "李四"


async def test_oidc_domain_restriction(anon, monkeypatch):
    issuer = "https://sso.corp.local"

    def handler(request):
        url = str(request.url)
        if url.endswith("openid-configuration"):
            return httpx.Response(200, json={"authorization_endpoint": f"{issuer}/a", "token_endpoint": f"{issuer}/t", "userinfo_endpoint": f"{issuer}/u"})
        if url.endswith("/t"):
            return httpx.Response(200, json={"access_token": "x"})
        return httpx.Response(200, json={"sub": "1", "email": "x@gmail.example"})

    s = get_settings()
    for key, value in {"oidc_enabled": True, "oidc_issuer": issuer, "oidc_allowed_domains": "corp.local"}.items():
        monkeypatch.setattr(s, key, value)
    monkeypatch.setattr(sso, "oidc_transport", httpx.MockTransport(handler))
    monkeypatch.setitem(sso._discovery, "data", None)
    start = await anon.get("/api/auth/oidc/login")
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    done = await anon.get("/api/auth/oidc/callback", params={"code": "c", "state": state})
    assert "sso_error" in done.headers["location"]


# ------------------------------------------------------------------ 审计日志


async def test_audit_logs(admin, member, anon):
    await anon.post("/api/auth/login", json={"email": "member@test.local", "password": "bad"})
    pid = (await member.post("/api/pages", json={"title": "要导出的页面", "private": True})).json()["id"]
    await member.get(f"/api/pages/{pid}/export", params={"format": "md"})
    await member.put(f"/api/pages/{pid}/sharing", json={"mode": "custom", "entries": []})
    assert (await member.get("/api/audit-logs")).status_code == 403

    page = (await admin.get("/api/audit-logs")).json()
    actions = [i["action"] for i in page["items"]]
    for a in ("login", "login.failed", "page.export", "page.share"):
        assert a in actions
    failed = next(i for i in page["items"] if i["action"] == "login.failed")
    assert failed["user_email"] == "member@test.local" and failed["user_id"] is None

    only = (await admin.get("/api/audit-logs", params={"action": "page."})).json()
    assert only["total"] == 2 and all(i["action"].startswith("page.") for i in only["items"])
    found = (await admin.get("/api/audit-logs", params={"q": "要导出"})).json()
    assert found["total"] == 2
    csv_resp = await admin.get("/api/audit-logs/export", params={"action": "page.export"})
    assert csv_resp.status_code == 200 and "要导出的页面" in csv_resp.content.decode("utf-8-sig")
    assert "audit.export" in (await admin.get("/api/audit-logs/actions")).json()


async def test_maintenance_prunes(monkeypatch):
    from datetime import UTC, datetime, timedelta

    async with SessionLocal() as session:
        session.add(AuditLog(action="old", at=datetime.now(UTC) - timedelta(days=400)))
        session.add(AuditLog(action="new"))
        session.add(Job(type="x", payload={}, status="running", attempts=1, max_attempts=3,
                        locked_at=datetime.now(UTC) - timedelta(hours=2)))
        await session.commit()
    await worker.maintenance()
    async with SessionLocal() as session:
        assert [a.action for a in (await session.execute(select(AuditLog))).scalars()] == ["new"]
        assert (await session.execute(select(Job))).scalar_one().status == "queued"
    assert Notification  # noqa: B018
