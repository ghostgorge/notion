"""页面权限、私人页面、团队与共享。"""

from helpers import user_id


async def _ids(client, path="/api/pages"):
    return {p["id"] for p in (await client.get(path)).json()}


async def test_default_team_space_is_editable_by_everyone(member, other):
    page = (await member.post("/api/pages", json={"title": "团队页面"})).json()
    assert page["my_level"] == "full" or page["my_level"] == "edit"
    assert page["id"] in await _ids(other)
    assert (await other.patch(f"/api/pages/{page['id']}", json={"title": "改名"})).status_code == 200


async def test_private_page_hidden_from_others(member, other, admin):
    page = (await member.post("/api/pages", json={"title": "我的笔记", "private": True})).json()
    assert page["is_private"] is True
    assert page["my_level"] == "full"
    child = (await member.post("/api/pages", json={"title": "子页面", "parent_id": page["id"]})).json()

    assert page["id"] not in await _ids(other)
    assert child["id"] not in await _ids(other)
    assert (await other.get(f"/api/pages/{page['id']}")).status_code == 404
    assert (await other.get(f"/api/pages/{child['id']}")).status_code == 404
    assert (await other.patch(f"/api/pages/{child['id']}", json={"title": "x"})).status_code == 404
    hits = (await other.get("/api/search", params={"q": "笔记"})).json()
    assert hits == []
    # 管理员可以看到全部
    assert page["id"] in await _ids(admin)


async def test_share_with_user_and_levels(member, other):
    page = (await member.post("/api/pages", json={"title": "方案", "private": True})).json()
    oid = await user_id(other)
    sharing = (
        await member.put(
            f"/api/pages/{page['id']}/sharing",
            json={"mode": "custom", "entries": [{"subject_type": "user", "subject_id": oid, "level": "view"}]},
        )
    ).json()
    names = {e["name"]: e["level"] for e in sharing["entries"]}
    assert names == {"成员": "full", "同事": "view"}

    got = (await other.get(f"/api/pages/{page['id']}")).json()
    assert got["my_level"] == "view"
    assert (await other.patch(f"/api/pages/{page['id']}", json={"title": "x"})).status_code == 403
    assert (await other.post("/api/pages", json={"parent_id": page["id"]})).status_code == 403
    assert (await other.put(f"/api/pages/{page['id']}/sharing", json={"mode": "inherit"})).status_code == 403

    # 收到共享通知
    notes = (await other.get("/api/notifications")).json()
    assert notes[0]["type"] == "share" and notes[0]["page_title"] == "方案"
    assert (await other.get("/api/notifications/unread-count")).json() == {"count": 1}
    await other.post("/api/notifications/read", json={})
    assert (await other.get("/api/notifications/unread-count")).json() == {"count": 0}


async def test_group_permissions(admin, member, other):
    oid = await user_id(other)
    group = (await admin.post("/api/groups", json={"name": "研发部", "member_ids": [oid]})).json()
    assert group["member_ids"] == [oid]
    assert (await member.post("/api/groups", json={"name": "x"})).status_code == 403
    assert (await admin.post("/api/groups", json={"name": "研发部"})).status_code == 409

    page = (await member.post("/api/pages", json={"title": "研发规范", "private": True})).json()
    await member.put(
        f"/api/pages/{page['id']}/sharing",
        json={"mode": "custom", "entries": [{"subject_type": "group", "subject_id": group["id"], "level": "edit"}]},
    )
    child = (await member.post("/api/pages", json={"title": "代码评审", "parent_id": page["id"]})).json()
    # 子页面继承团队权限
    assert (await other.get(f"/api/pages/{child['id']}")).json()["my_level"] == "edit"
    sharing = (await other.get(f"/api/pages/{child['id']}/sharing")).json()
    assert sharing["mode"] == "inherit" and sharing["inherited_from"]["id"] == page["id"]

    # 移出团队后失去权限
    await admin.put(f"/api/groups/{group['id']}", json={"name": "研发部", "member_ids": []})
    assert (await other.get(f"/api/pages/{child['id']}")).status_code == 404

    # 删除团队时清理授权
    await admin.delete(f"/api/groups/{group['id']}")
    sharing = (await member.get(f"/api/pages/{page['id']}/sharing")).json()
    assert [e["subject_type"] for e in sharing["entries"]] == ["user"]


async def test_shared_child_visible_without_parent(member, other):
    parent = (await member.post("/api/pages", json={"title": "私密目录", "private": True})).json()
    child = (await member.post("/api/pages", json={"title": "公开说明", "parent_id": parent["id"]})).json()
    await member.put(
        f"/api/pages/{child['id']}/sharing",
        json={"mode": "custom", "entries": [{"subject_type": "everyone", "level": "comment"}]},
    )
    ids = await _ids(other)
    assert child["id"] in ids and parent["id"] not in ids
    detail = (await other.get(f"/api/pages/{child['id']}")).json()
    assert detail["my_level"] == "comment"
    assert detail["breadcrumbs"] == []  # 无权查看的上级不出现在路径中


async def test_restrict_back_to_inherit(member, other):
    page = (await member.post("/api/pages", json={"title": "临时", "private": True})).json()
    assert page["id"] not in await _ids(other)
    await member.put(f"/api/pages/{page['id']}/sharing", json={"mode": "inherit"})
    assert page["id"] in await _ids(other)


async def test_trash_and_files_follow_permissions(member, other):
    page = (await member.post("/api/pages", json={"title": "私有附件", "private": True})).json()
    up = await member.post("/api/files", files={"file": ("a.txt", b"secret", "text/plain")}, data={"page_id": page["id"]})
    fid = up.json()["id"]
    assert (await member.get(f"/api/files/{fid}")).status_code == 200
    assert (await other.get(f"/api/files/{fid}")).status_code == 404
    assert (await other.delete(f"/api/pages/{page['id']}")).status_code == 404
    await member.delete(f"/api/pages/{page['id']}")
    assert page["id"] not in {p["id"] for p in (await other.get("/api/trash")).json()}
    assert page["id"] in {p["id"] for p in (await member.get("/api/trash")).json()}
