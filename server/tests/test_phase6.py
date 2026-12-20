"""第六阶段：登录锁定、密码策略、双因素认证、会话吊销、组织设置、授权许可与座席、对外分享、管理概览、监控指标。"""

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import update

from app import license as lic
from app import totp
from app.collab import authorize
from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import ShareLink
from app.security import create_token

from .conftest import ADMIN, MEMBER


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def _login(client, email, password, **extra):
    return await client.post("/api/auth/login", json={"email": email, "password": password, **extra})


# ------------------------------------------------------------------ 登录锁定


async def test_account_lockout_and_admin_unlock(anon, admin):
    for _ in range(5):
        assert (await _login(anon, MEMBER["email"], "wrong")).status_code == 400
    # 锁定期内即使密码正确也拒绝
    locked = await _login(anon, MEMBER["email"], MEMBER["password"])
    assert locked.status_code == 429
    assert "分钟后再试" in locked.json()["detail"]
    logs = (await admin.get("/api/audit-logs", params={"action": "login.locked"})).json()
    assert any(r["action"] == "login.locked" for r in logs["items"])
    assert (await admin.get("/api/admin/overview")).json()["users"]["locked"] == 1

    users = (await admin.get("/api/users")).json()
    member_id = next(u["id"] for u in users if u["email"] == MEMBER["email"])
    assert (await admin.post(f"/api/users/{member_id}/unlock")).status_code == 204
    assert (await _login(anon, MEMBER["email"], MEMBER["password"])).status_code == 200


async def test_success_resets_failure_counter(anon):
    for _ in range(4):
        await _login(anon, MEMBER["email"], "wrong")
    assert (await _login(anon, MEMBER["email"], MEMBER["password"])).status_code == 200
    for _ in range(4):
        await _login(anon, MEMBER["email"], "wrong")
    assert (await _login(anon, MEMBER["email"], MEMBER["password"])).status_code == 200


async def test_ip_lock_cannot_be_dodged_with_forged_forwarded_for(anon):
    # 换着账号名猜密码：单个账号不触发锁定，但同一来源 IP 会被锁定。
    # 伪造 X-Forwarded-For 第一段不能绕过（只取最后一段）
    for i in range(30):
        await anon.post("/api/auth/login", json={"email": f"u{i}@x.local", "password": "x"},
                        headers={"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.9"})
    resp = await anon.post("/api/auth/login", json=MEMBER, headers={"X-Forwarded-For": "10.9.9.9, 203.0.113.9"})
    assert resp.status_code == 429
    # 其他来源不受影响
    ok = await anon.post("/api/auth/login", json=MEMBER, headers={"X-Forwarded-For": "198.51.100.7"})
    assert ok.status_code == 200


# ------------------------------------------------------------------ 密码策略


async def test_password_policy(admin, member, anon):
    cfg = (await anon.get("/api/config")).json()
    assert "至少 8 位" in cfg["password_policy"]
    weak = await admin.post("/api/users", json={"email": "weak@test.local", "name": "x", "password": "abcdefgh"})
    assert weak.status_code == 400 and "太简单" in weak.json()["detail"]
    short = await admin.post("/api/users", json={"email": "weak@test.local", "name": "x", "password": "a1"})
    assert short.status_code == 400 and "太短" in short.json()["detail"]
    named = await admin.post("/api/users", json={"email": "zhangsan@test.local", "name": "x", "password": "zhangsan-2024"})
    assert named.status_code == 400 and "账号名" in named.json()["detail"]
    same = await member.patch("/api/auth/me", json={"old_password": MEMBER["password"], "new_password": MEMBER["password"]})
    assert same.status_code == 400


async def test_password_change_revokes_other_sessions():
    a, b = _client(), _client()
    try:
        for c in (a, b):
            c.headers["Authorization"] = f"Bearer {(await _login(c, **MEMBER)).json()['token']}"
        changed = await a.patch("/api/auth/me", json={"old_password": MEMBER["password"], "new_password": "Brand-new-77"})
        assert changed.status_code == 200
        new_token = changed.json()["token"]
        assert new_token
        # 另一个设备的旧令牌立即失效
        stale = await b.get("/api/auth/me")
        assert stale.status_code == 401 and "重新登录" in stale.json()["detail"]
        a.headers["Authorization"] = f"Bearer {new_token}"
        assert (await a.get("/api/auth/me")).status_code == 200
    finally:
        await a.aclose()
        await b.aclose()


async def test_password_expiry_flag(member, monkeypatch):
    assert (await member.get("/api/auth/me")).json()["password_expired"] is False
    monkeypatch.setattr(get_settings(), "password_max_age_days", 90)
    assert (await member.get("/api/auth/me")).json()["password_expired"] is False
    async with SessionLocal() as s:
        from app.models import User

        await s.execute(update(User).where(User.email == MEMBER["email"])
                        .values(password_changed_at=datetime.now(UTC) - timedelta(days=100)))
        await s.commit()
    assert (await member.get("/api/auth/me")).json()["password_expired"] is True


# ------------------------------------------------------------------ 会话吊销


async def test_force_logout_and_logout_all(admin, member):
    me = (await member.get("/api/auth/me")).json()
    old_token = member.headers["Authorization"][7:]
    scope = {"path": f"/collab/{(await member.post('/api/pages', json={'title': 'x'})).json()['id']}",
             "query_string": f"token={old_token}".encode(), "headers": []}
    assert await authorize(scope) is not None

    assert (await admin.post(f"/api/users/{me['id']}/revoke-sessions")).status_code == 204
    assert (await member.get("/api/auth/me")).status_code == 401
    assert await authorize(scope) is None  # 协同连接也一并失效

    async with _client() as c:
        c.headers["Authorization"] = f"Bearer {(await _login(c, **MEMBER)).json()['token']}"
        assert (await c.post("/api/auth/logout-all")).status_code == 204
        assert (await c.get("/api/auth/me")).status_code == 401
    # 旧版本令牌（没有 ver 字段的令牌视为版本 0）同样失效
    assert (await _client().get("/api/auth/me", headers={"Authorization": f"Bearer {create_token(uuid.UUID(me['id']))}"})).status_code == 401


# ------------------------------------------------------------------ 双因素认证


async def _enable_mfa(client) -> tuple[str, list[str]]:
    setup = (await client.post("/api/auth/2fa/setup")).json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    assert setup["qr"].startswith("data:image/svg+xml")
    assert (await client.post("/api/auth/2fa/enable", json={"code": "000000" if totp.now_code(setup["secret"]) != "000000" else "111111"})).status_code == 400
    resp = await client.post("/api/auth/2fa/enable", json={"code": totp.now_code(setup["secret"])})
    assert resp.status_code == 200, resp.text
    codes = resp.json()["recovery_codes"]
    assert len(codes) == 8
    return setup["secret"], codes


def test_totp_rfc6238_vector():
    # RFC 6238 附录 B 的 SHA1 测试向量（密钥 "12345678901234567890"）
    import base64

    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp.code_at(secret, 59 // 30) == "287082"
    assert totp.code_at(secret, 1111111109 // 30) == "081804"


async def test_mfa_login_flow_and_recovery_codes(member, anon):
    secret, codes = await _enable_mfa(member)
    assert (await member.get("/api/auth/me")).json()["mfa_enabled"] is True

    step1 = await _login(anon, **MEMBER)
    assert step1.status_code == 200
    assert step1.json()["mfa_required"] is True and step1.json()["token"] is None
    bad = await _login(anon, **MEMBER, otp="123456" if totp.now_code(secret) != "123456" else "654321")
    assert bad.status_code == 400
    good = await _login(anon, **MEMBER, otp=totp.now_code(secret))
    assert good.status_code == 200 and good.json()["token"]

    # 恢复码只能用一次
    assert (await _login(anon, **MEMBER, otp=codes[0])).json()["token"]
    assert (await _login(anon, **MEMBER, otp=codes[0])).status_code == 400

    # 关闭需要密码 + 验证码
    assert (await member.post("/api/auth/2fa/disable", json={"password": "x", "code": totp.now_code(secret)})).status_code == 400
    ok = await member.post("/api/auth/2fa/disable", json={"password": MEMBER["password"], "code": totp.now_code(secret)})
    assert ok.status_code == 204
    assert (await _login(anon, **MEMBER)).json()["token"]


async def test_mfa_wrong_codes_count_towards_lockout(member, anon):
    secret, _ = await _enable_mfa(member)
    wrong = "000000" if totp.now_code(secret) != "000000" else "111111"
    for _ in range(5):
        await _login(anon, **MEMBER, otp=wrong)
    assert (await _login(anon, **MEMBER, otp=totp.now_code(secret))).status_code == 429


async def test_org_mfa_requirement_and_admin_reset(admin, member):
    # 管理员自己没启用时不能强制要求
    assert (await admin.put("/api/admin/settings", json={"mfa_required": "all"})).status_code == 400
    await _enable_mfa(admin)
    resp = await admin.put("/api/admin/settings", json={"mfa_required": "all"})
    assert resp.status_code == 200 and resp.json()["mfa_required"] == "all"
    me = (await member.get("/api/auth/me")).json()
    assert me["mfa_setup_required"] is True

    secret, _ = await _enable_mfa(member)
    assert (await member.get("/api/auth/me")).json()["mfa_setup_required"] is False
    # 组织要求时不能自行关闭
    no = await member.post("/api/auth/2fa/disable", json={"password": MEMBER["password"], "code": totp.now_code(secret)})
    assert no.status_code == 400
    # 管理员重置（手机丢失）
    assert (await admin.post(f"/api/users/{me['id']}/reset-2fa")).status_code == 204
    async with _client() as c:
        r = await _login(c, **MEMBER)
        assert r.json()["token"] and r.json()["user"]["mfa_enabled"] is False


# ------------------------------------------------------------------ 组织设置与水印


async def test_org_settings(admin, member):
    assert (await member.get("/api/admin/settings")).status_code == 403
    resp = await admin.put("/api/admin/settings", json={"watermark_enabled": True, "watermark_text": "{name} 内部资料"})
    assert resp.status_code == 200
    org = (await member.get("/api/org")).json()
    assert org["watermark_enabled"] is True and org["watermark_text"] == "{name} 内部资料"
    assert "license" not in (await admin.get("/api/admin/settings")).json()
    assert (await admin.put("/api/admin/settings", json={"mfa_required": "everyone"})).status_code == 422


# ------------------------------------------------------------------ 授权许可与座席


@pytest.fixture
def vendor_key(monkeypatch):
    key = Ed25519PrivateKey.generate()
    pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    monkeypatch.setattr(get_settings(), "license_public_key", pem)
    return key


def _issue(key, seats=4, days=30, **kw) -> str:
    now = datetime.now(UTC)
    return lic.sign(key, lic.License(
        customer="测试集团", seats=seats, issued_at=now.date().isoformat(),
        expires_at=(now + timedelta(days=days)).date().isoformat() if days is not None else None,
        license_id="L-1", **kw,
    ))


async def test_license_upload_and_seat_limit(admin, vendor_key):
    status = (await admin.get("/api/admin/license")).json()
    assert status["licensed"] is False and status["seat_limit"] is None  # 默认不强制

    assert (await admin.put("/api/admin/license", json={"license": "WM1.abc.def"})).status_code == 400
    other = Ed25519PrivateKey.generate()
    forged = await admin.put("/api/admin/license", json={"license": _issue(other)})
    assert forged.status_code == 400 and "签名无效" in forged.json()["detail"]
    expired = await admin.put("/api/admin/license", json={"license": _issue(vendor_key, days=-2)})
    assert expired.status_code == 400

    resp = await admin.put("/api/admin/license", json={"license": _issue(vendor_key, seats=4)})
    assert resp.status_code == 200, resp.text
    info = resp.json()
    assert info["licensed"] is True and info["customer"] == "测试集团" and info["seat_limit"] == 4
    assert info["active_users"] == 3 and info["edition_name"] == "企业版"

    ok = await admin.post("/api/users", json={"email": "n1@test.local", "name": "a", "password": "Seat-pass-1"})
    assert ok.status_code == 201
    full = await admin.post("/api/users", json={"email": "n2@test.local", "name": "b", "password": "Seat-pass-2"})
    assert full.status_code == 403 and "座席" in full.json()["detail"]
    # 停用一个再启用另一个
    assert (await admin.patch(f"/api/users/{ok.json()['id']}", json={"is_active": False})).status_code == 200
    assert (await admin.post("/api/users", json={"email": "n2@test.local", "name": "b", "password": "Seat-pass-2"})).status_code == 201
    again = await admin.patch(f"/api/users/{ok.json()['id']}", json={"is_active": True})
    assert again.status_code == 403
    assert (await admin.get("/api/admin/overview")).json()["license"]["seat_limit"] == 4


async def test_unlicensed_enforced_seats(admin, monkeypatch):
    monkeypatch.setattr(get_settings(), "license_enforce", True)
    monkeypatch.setattr(get_settings(), "unlicensed_seats", 3)
    resp = await admin.post("/api/users", json={"email": "n1@test.local", "name": "a", "password": "Seat-pass-1"})
    assert resp.status_code == 403


def test_license_cli_roundtrip(tmp_path, monkeypatch, capsys):
    lic._cli(["keygen", "--out", str(tmp_path / "vendor")])
    monkeypatch.setattr(get_settings(), "license_public_key", (tmp_path / "vendor.pub").read_text())
    lic._cli(["issue", "--key", str(tmp_path / "vendor.key"), "--customer", "某某集团", "--seats", "500", "--days", "365"])
    text = capsys.readouterr().out.strip().splitlines()[-1]
    parsed = lic.parse(text)
    assert parsed.customer == "某某集团" and parsed.seats == 500 and not parsed.expired


# ------------------------------------------------------------------ 对外分享


async def _page(client, title, markdown="", parent_id=None, private=True):
    # 对外分享需要「完全控制」：私人页面的所有者拥有完全控制
    body = {"title": title, "markdown": markdown, "private": private and not parent_id}
    if parent_id:
        body["parent_id"] = parent_id
    resp = await client.post("/api/pages", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_public_share_link(member, other, anon, admin):
    root = await _page(member, "对外介绍", "公司简介正文。")
    child = await _page(member, "产品清单", "产品 A、产品 B", parent_id=root)
    secret = await _page(member, "内部报价", "底价 100 万")
    await member.post(f"/api/pages/{root}/content", json={"content": f"简介，详见 [[产品清单]] 与 [[内部报价]]", "mode": "append"})
    upload = await member.post("/api/files", files={"file": ("手册.pdf", b"%PDF-1.4 x", "application/pdf")}, data={"page_id": child})
    private_file = await member.post("/api/files", files={"file": ("底价.pdf", b"%PDF-1.4 y", "application/pdf")}, data={"page_id": secret})

    # 没有完全访问权限的人不能创建
    assert (await other.post(f"/api/pages/{root}/shares", json={})).status_code in (403, 404)
    shared = await _page(member, "全员可编辑", "x", private=False)
    assert (await member.post(f"/api/pages/{shared}/shares", json={})).status_code == 403  # 只有可编辑权限
    resp = await member.post(f"/api/pages/{root}/shares", json={"include_children": True, "expires_days": 7})
    assert resp.status_code == 201, resp.text
    share = resp.json()
    assert share["url"] == f"/s/{share['token']}" and share["active"] and share["expires_at"]

    view = (await anon.get(f"/api/public/share/{share['token']}")).json()
    assert view["locked"] is False and view["title"] == "对外介绍"
    assert "公司简介" in view["html"]
    assert f"/s/{share['token']}?page={child}" in view["html"]  # 范围内链接改写为分享地址
    assert "/p/" not in view["html"] and "share-private" in view["html"]  # 范围外的链接不泄露地址
    assert [c["title"] for c in view["children"]] == ["产品清单"]

    sub = (await anon.get(f"/api/public/share/{share['token']}", params={"page": child})).json()
    assert sub["breadcrumb"][0]["id"] == root and sub["attachments"][0]["name"] == "手册.pdf"
    f = await anon.get(sub["attachments"][0]["url"])
    assert f.status_code == 200 and f.content == b"%PDF-1.4 x"
    # 范围外页面与附件不可访问
    assert (await anon.get(f"/api/public/share/{share['token']}", params={"page": secret})).status_code == 404
    assert (await anon.get(f"/api/public/share/{share['token']}/files/{private_file.json()['id']}")).status_code == 404

    listed = (await member.get(f"/api/pages/{root}/shares")).json()
    assert listed[0]["view_count"] == 2
    assert len((await admin.get("/api/shares")).json()) == 1

    assert (await member.delete(f"/api/shares/{share['id']}")).status_code == 204
    assert (await anon.get(f"/api/public/share/{share['token']}")).status_code == 404


async def test_share_password_expiry_and_policy(member, admin):
    pid = await _page(member, "合同草案", "条款一")
    share = (await member.post(f"/api/pages/{pid}/shares", json={"password": "Open-123"})).json()
    async with _client() as visitor:
        locked = (await visitor.get(f"/api/public/share/{share['token']}")).json()
        assert locked["locked"] is True and "html" not in locked
        assert (await visitor.post(f"/api/public/share/{share['token']}/unlock", json={"password": "nope"})).status_code == 400
        ok = await visitor.post(f"/api/public/share/{share['token']}/unlock", json={"password": "Open-123"})
        assert ok.status_code == 200
        view = (await visitor.get(f"/api/public/share/{share['token']}")).json()
        assert view["locked"] is False and "条款一" in view["html"]

    # 过期
    async with SessionLocal() as s:
        await s.execute(update(ShareLink).values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
        await s.commit()
    async with _client() as visitor:
        assert (await visitor.get(f"/api/public/share/{share['token']}")).status_code == 404

    # 组织策略
    await admin.put("/api/admin/settings", json={"share_require_password": True, "share_max_days": 30})
    assert (await member.post(f"/api/pages/{pid}/shares", json={"expires_days": 7})).status_code == 400
    assert (await member.post(f"/api/pages/{pid}/shares", json={"password": "Pw-12345"})).status_code == 400  # 长期有效超出上限
    assert (await member.post(f"/api/pages/{pid}/shares", json={"password": "Pw-12345", "expires_days": 30})).status_code == 201
    await admin.put("/api/admin/settings", json={"share_enabled": False})
    assert (await member.post(f"/api/pages/{pid}/shares", json={"password": "Pw-12345", "expires_days": 3})).status_code == 403


# ------------------------------------------------------------------ 管理概览与监控


async def test_admin_overview(admin, member):
    await _page(member, "文档一", "内容")
    data = (await admin.get("/api/admin/overview")).json()
    assert data["users"]["total"] == 3 and data["users"]["active"] == 3
    assert data["content"]["docs"] >= 1
    assert "queued" in data["jobs"] and data["version"]
    assert (await member.get("/api/admin/overview")).status_code == 403


async def test_metrics_and_security_headers(anon, monkeypatch):
    await anon.get("/api/config")
    resp = await anon.get("/metrics")
    assert resp.status_code == 200
    text = resp.text
    assert 'weimian_http_requests_total{method="GET",route="/api/config",status="200"}' in text
    assert "weimian_users_active 3" in text and "weimian_database_up 1" in text

    cfg = await anon.get("/api/config")
    assert cfg.headers["x-content-type-options"] == "nosniff"
    me = await anon.post("/api/auth/login", json=ADMIN)
    assert me.headers["cache-control"] == "no-store"

    monkeypatch.setattr(get_settings(), "metrics_token", "scrape-secret")
    assert (await anon.get("/metrics")).status_code == 401
    assert (await anon.get("/metrics", headers={"Authorization": "Bearer scrape-secret"})).status_code == 200


async def test_revoked_session_drops_open_collab_connections(admin, member):
    from app.collab import Connection
    from app.collab import app as collab_app

    pid = (await member.post("/api/pages", json={"title": "协同下线"})).json()["id"]
    me = (await member.get("/api/auth/me")).json()
    room = await collab_app.manager.acquire(uuid.UUID(pid))
    conn = Connection(uuid.UUID(me["id"]), token_version=0)
    room.join(conn)
    try:
        assert await collab_app.revoke_stale_sessions() == 0
        assert (await admin.post(f"/api/users/{me['id']}/revoke-sessions")).status_code == 204
        assert await collab_app.revoke_stale_sessions() == 1
        assert conn.closed
    finally:
        room.leave(conn)
        await collab_app.manager.release(room)
