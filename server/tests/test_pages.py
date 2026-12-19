async def _create(client, title, parent_id=None):
    resp = await client.post("/api/pages", json={"title": title, "parent_id": parent_id})
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_tree_and_breadcrumbs(admin, member):
    root = await _create(admin, "产品部")
    child = await _create(member, "需求池", root["id"])
    grandchild = await _create(member, "Q1 需求", child["id"])

    pages = (await member.get("/api/pages")).json()
    assert {p["id"] for p in pages} == {root["id"], child["id"], grandchild["id"]}

    detail = (await member.get(f"/api/pages/{grandchild['id']}")).json()
    assert [c["title"] for c in detail["breadcrumbs"]] == ["产品部", "需求池"]


async def test_update_title_and_icon(member):
    page = await _create(member, "")
    resp = await member.patch(f"/api/pages/{page['id']}", json={"title": "周报", "icon": "📅"})
    assert resp.json()["title"] == "周报"
    assert resp.json()["icon"] == "📅"


async def test_move_and_reorder(member):
    a = await _create(member, "A")
    b = await _create(member, "B")
    c = await _create(member, "C")

    # 把 C 移到 A 前面
    await member.post(f"/api/pages/{c['id']}/move", json={"parent_id": None, "before_id": a["id"]})
    pages = sorted((await member.get("/api/pages")).json(), key=lambda p: p["position"])
    assert [p["title"] for p in pages] == ["C", "A", "B"]

    # 把 A 移到 B 下面
    moved = (await member.post(f"/api/pages/{a['id']}/move", json={"parent_id": b["id"]})).json()
    assert moved["parent_id"] == b["id"]

    # 不能移动到自己的子页面下
    resp = await member.post(f"/api/pages/{b['id']}/move", json={"parent_id": a["id"]})
    assert resp.status_code == 400


async def test_trash_restore_and_purge(admin, member):
    root = await _create(member, "项目")
    child = await _create(member, "子页面", root["id"])

    assert (await member.delete(f"/api/pages/{root['id']}")).status_code == 204
    assert (await member.get("/api/pages")).json() == []
    assert (await member.get(f"/api/pages/{child['id']}")).status_code == 404
    trash = (await member.get("/api/trash")).json()
    assert [t["id"] for t in trash] == [root["id"]]

    assert (await member.post(f"/api/pages/{root['id']}/restore")).status_code == 200
    assert len((await member.get("/api/pages")).json()) == 2

    await member.delete(f"/api/pages/{root['id']}")
    # 管理员可以彻底删除别人的页面
    assert (await admin.delete(f"/api/pages/{root['id']}/permanent")).status_code == 204
    assert (await member.get("/api/trash")).json() == []


async def test_restore_child_when_parent_gone(member):
    root = await _create(member, "父")
    child = await _create(member, "子", root["id"])
    await member.delete(f"/api/pages/{child['id']}")
    await member.delete(f"/api/pages/{root['id']}")
    restored = (await member.post(f"/api/pages/{child['id']}/restore")).json()
    assert restored["parent_id"] is None


async def test_member_cannot_purge_others_page(admin, member):
    page = await _create(admin, "管理员的页面")
    await admin.delete(f"/api/pages/{page['id']}")
    assert (await member.delete(f"/api/pages/{page['id']}/permanent")).status_code == 403


async def test_favorites(member):
    page = await _create(member, "常用")
    assert (await member.put(f"/api/pages/{page['id']}/favorite")).status_code == 204
    assert (await member.put(f"/api/pages/{page['id']}/favorite")).status_code == 204  # 幂等
    assert [p["id"] for p in (await member.get("/api/favorites")).json()] == [page["id"]]
    assert (await member.get(f"/api/pages/{page['id']}")).json()["is_favorite"] is True
    await member.delete(f"/api/pages/{page['id']}/favorite")
    assert (await member.get("/api/favorites")).json() == []


async def test_search_title(member):
    await _create(member, "2026 年度预算")
    await _create(member, "团建方案")
    hits = (await member.get("/api/search", params={"q": "预算"})).json()
    assert [h["title"] for h in hits] == ["2026 年度预算"]
    # 通配符要按字面匹配
    assert (await member.get("/api/search", params={"q": "%"})).json() == []
