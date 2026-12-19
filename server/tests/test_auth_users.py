from .conftest import MEMBER


async def test_login_and_me(admin, anon):
    resp = await admin.get("/api/auth/me")
    assert resp.status_code == 200
    assert resp.json()["role"] == "admin"

    assert (await anon.get("/api/auth/me")).status_code == 401
    bad = await anon.post("/api/auth/login", json={"email": MEMBER["email"], "password": "wrong-password"})
    assert bad.status_code == 400


async def test_login_sets_cookie(anon):
    resp = await anon.post("/api/auth/login", json={"email": MEMBER["email"].upper(), "password": MEMBER["password"]})
    assert resp.status_code == 200
    assert "weimian_token" in resp.cookies
    # 只靠 Cookie 也能访问
    assert (await anon.get("/api/auth/me")).status_code == 200


async def test_admin_manages_users(admin, member, anon):
    created = await admin.post(
        "/api/users", json={"email": "new@test.local", "name": "新同事", "password": "new-pass-123"}
    )
    assert created.status_code == 201
    user_id = created.json()["id"]
    assert (await admin.post("/api/users", json={"email": "NEW@test.local", "name": "x", "password": "12345678"})).status_code == 409

    # 普通成员不能创建用户
    assert (await member.post("/api/users", json={"email": "a@b.c", "name": "x", "password": "12345678"})).status_code == 403

    # 停用后无法登录
    assert (await admin.patch(f"/api/users/{user_id}", json={"is_active": False})).status_code == 200
    resp = await anon.post("/api/auth/login", json={"email": "new@test.local", "password": "new-pass-123"})
    assert resp.status_code == 403


async def test_admin_cannot_demote_self(admin):
    me = (await admin.get("/api/auth/me")).json()
    resp = await admin.patch(f"/api/users/{me['id']}", json={"role": "member"})
    assert resp.status_code == 400


async def test_change_own_password(member, anon):
    bad = await member.patch("/api/auth/me", json={"old_password": "nope", "new_password": "another-pass-1"})
    assert bad.status_code == 400
    ok = await member.patch("/api/auth/me", json={"old_password": MEMBER["password"], "new_password": "another-pass-1"})
    assert ok.status_code == 200
    resp = await anon.post("/api/auth/login", json={"email": MEMBER["email"], "password": "another-pass-1"})
    assert resp.status_code == 200
