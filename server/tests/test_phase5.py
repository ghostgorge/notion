"""第五阶段：双向链接、反向链接与未链接提及、标签、关系图谱、每日笔记、
Markdown 扩展语法（[[链接]]、#标签、$公式$）以及 Markdown 库（zip）导入导出。"""

import io
import zipfile

from PIL import Image


def _png(color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, "PNG")
    return buf.getvalue()


async def _page(client, title, markdown=None, parent_id=None, private=False) -> str:
    body = {"title": title, "private": private}
    if markdown is not None:
        body["markdown"] = markdown
    if parent_id:
        body["parent_id"] = parent_id
    resp = await client.post("/api/pages", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _write(client, pid, markdown, mode="replace"):
    resp = await client.post(f"/api/pages/{pid}/content", json={"content": markdown, "mode": mode})
    assert resp.status_code == 200, resp.text


async def _md(client, pid) -> str:
    return (await client.get(f"/api/pages/{pid}/content")).json()["content"]


async def test_wikilinks_backlinks_and_mentions(member):
    a = await _page(member, "出差管理办法", "住宿每晚不超过 500 元。")
    b = await _page(member, "报销流程", "报销前请先阅读 [[出差管理办法]]，再填写单据。")
    c = await _page(member, "新人须知", "入职后请了解出差管理办法和考勤制度。")

    # [[标题]] 在保存时解析为页面链接，导出为指向页面的 Markdown 链接
    assert f"[出差管理办法](/p/{a})" in await _md(member, b)

    data = (await member.get(f"/api/pages/{a}/backlinks")).json()
    assert [x["id"] for x in data["links"]] == [b]
    assert "出差管理办法" in data["links"][0]["snippet"]
    assert [x["id"] for x in data["mentions"]] == [c]

    # 通过正文接口写入同样会更新链接；去掉链接后反向链接随之消失
    await _write(member, c, f"入职后请了解 [出差管理办法](/p/{a})。")
    data = (await member.get(f"/api/pages/{a}/backlinks")).json()
    assert {x["id"] for x in data["links"]} == {b, c} and data["mentions"] == []
    await _write(member, b, "流程已更新。")
    assert [x["id"] for x in (await member.get(f"/api/pages/{a}/backlinks")).json()["links"]] == [c]

    # 未创建的 [[页面]] 保留为没有 id 的链接
    d = await _page(member, "草稿", "待补充 [[还没写的页面]]")
    assert "[[还没写的页面]]" in await _md(member, d)


async def test_backlinks_and_graph_follow_permissions(member, other):
    a = await _page(member, "公开制度")
    secret = await _page(other, "私人笔记", f"引用 [公开制度](/p/{a})", private=True)
    assert (await member.get(f"/api/pages/{a}/backlinks")).json()["links"] == []
    assert [x["id"] for x in (await other.get(f"/api/pages/{a}/backlinks")).json()["links"]] == [secret]

    graph = (await member.get("/api/graph")).json()
    assert secret not in {n["id"] for n in graph["nodes"]} and graph["edges"] == []
    assert (await member.get(f"/api/pages/{secret}/backlinks")).status_code == 404
    assert (await member.get("/api/graph", params={"page_id": secret})).status_code == 404
    resolved = (await member.post("/api/links/resolve", json={"ids": [a, secret]})).json()
    assert set(resolved) == {a}


async def test_tags(member, other):
    p1 = await _page(member, "差旅", "#报销 #项目/研发 正文")
    p2 = await _page(member, "采购", "#报销 采购单")
    await _page(member, "代码", "`#不是标签` 与 \\#也不是 以及 #2024")
    await _page(other, "私人", "#报销", private=True)

    tags = {t["name"]: t["count"] for t in (await member.get("/api/tags")).json()}
    assert tags == {"报销": 2, "项目/研发": 1}
    assert [p["id"] for p in (await member.get("/api/tags/项目")).json()] == [p1]  # 包含子标签
    hits = (await member.get("/api/search", params={"q": "#报销"})).json()
    assert {h["id"] for h in hits} == {p1, p2} and all(h["match"] == "tag" for h in hits)
    md = await _md(member, p1)
    assert "#报销" in md and "#项目/研发" in md


async def test_graph_local_and_tags(member):
    a = await _page(member, "中心")
    b = await _page(member, "一层", f"[中心](/p/{a}) #主题")
    c = await _page(member, "二层", f"[一层](/p/{b})")
    lonely = await _page(member, "孤立页面")

    full = (await member.get("/api/graph")).json()
    ids = {n["id"] for n in full["nodes"]}
    assert {a, b, c, lonely} <= ids
    assert {(e["source"], e["target"]) for e in full["edges"]} == {(b, a), (c, b)}
    assert next(n for n in full["nodes"] if n["id"] == b)["degree"] == 2

    no_orphans = (await member.get("/api/graph", params={"orphans": "false"})).json()
    assert lonely not in {n["id"] for n in no_orphans["nodes"]}

    local = (await member.get("/api/graph", params={"page_id": a, "depth": 1})).json()
    assert {n["id"] for n in local["nodes"]} == {a, b}
    local2 = (await member.get("/api/graph", params={"page_id": a, "depth": 2})).json()
    assert {n["id"] for n in local2["nodes"]} == {a, b, c}

    with_tags = (await member.get("/api/graph", params={"tags": "true"})).json()
    assert any(n["id"] == "tag:主题" and n["kind"] == "tag" for n in with_tags["nodes"])
    assert {"source": b, "target": "tag:主题", "kind": "tag"} in with_tags["edges"]


async def test_suggest(member, other):
    await _page(member, "项目周报")
    await _page(member, "周报模板说明")
    await _page(other, "周报（私人）", private=True)
    names = [x["title"] for x in (await member.get("/api/links/suggest", params={"q": "周报"})).json()]
    assert names == ["周报模板说明", "项目周报"]  # 标题以关键词开头的排在前面
    recent = (await member.get("/api/links/suggest")).json()
    assert {x["title"] for x in recent} == {"项目周报", "周报模板说明"}


async def test_daily_note(member, other):
    first = (await member.post("/api/daily", json={"date": "2026-12-19"})).json()
    again = (await member.post("/api/daily", json={"date": "2026-12-19"})).json()
    assert first["id"] == again["id"] and first["title"] == "2026-12-19" and first["is_private"] is False
    assert "今日计划" in await _md(member, first["id"])
    folder = (await member.get(f"/api/pages/{first['parent_id']}")).json()
    assert folder["title"] == "每日笔记" and folder["is_private"] is True
    assert (await other.get(f"/api/pages/{first['id']}")).status_code == 404
    other_note = (await other.post("/api/daily", json={"date": "2026-12-19"})).json()
    assert other_note["id"] != first["id"]


async def test_math_and_extended_markdown_roundtrip(member):
    md = "质能方程 $E=mc^2$，价格 5 元。\n\n$$\n\\int_0^1 x^2\\,dx\n$$\n\n#物理 见 [[质能方程]]"
    pid = await _page(member, "公式", md)
    out = await _md(member, pid)
    assert "$E=mc^2$" in out and "$$\n\\int_0^1 x^2\\,dx\n$$" in out and "#物理" in out
    nodes = (await member.get(f"/api/pages/{pid}/content", params={"format": "json"})).json()["nodes"]
    types = [n["type"] for n in nodes]
    assert "mathBlock" in types
    text = (await member.get(f"/api/pages/{pid}/content", params={"format": "text"})).json()["content"]
    assert "E=mc^2" in text and "#物理" in text
    html = (await member.get(f"/api/pages/{pid}/content", params={"format": "html"})).json()["content"]
    assert 'data-type="mathInline"' in html and 'data-type="tag"' in html


def _zip(files: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data.encode() if isinstance(data, str) else data)
    return buf.getvalue()


async def _import(client, data: bytes, name="库.zip", parent_id=None):
    files = {"file": (name, data, "application/zip")}
    form = {"parent_id": parent_id} if parent_id else {}
    return await client.post("/api/import/vault", files=files, data=form)


async def _children(client, pid) -> dict[str, dict]:
    pages = (await client.get("/api/pages")).json()
    return {p["title"]: p for p in pages if p["parent_id"] == pid}


async def test_vault_import_notes_folders_links_assets(member):
    data = _zip({
        "我的库/首页.md": "---\ntags: [知识库, 入门]\naliases: [主页]\n---\n# 首页\n\n见 [[计划|项目计划]] 与 [[不存在]]。\n\n![[logo.png]]\n\n![示意](图片/示意图.png)\n\n[细则](项目/计划.md)",
        "我的库/项目.md": "项目总览 #项目",
        "我的库/项目/计划.md": "计划内容，返回 [[首页]]。",
        "我的库/logo.png": _png(),
        "我的库/图片/示意图.png": _png((0, 0, 255)),
        "我的库/附件/说明.txt": "未被引用的附件",
        "我的库/.obsidian/app.json": "{}",
        "__MACOSX/我的库/._首页.md": "junk",
        "../evil.md": "越界路径",
    })
    resp = await _import(member, data)
    assert resp.status_code == 201, resp.text
    root = resp.json()
    assert root["title"] == "库"
    top = await _children(member, root["id"])
    assert set(top) == {"首页", "项目"}  # 「项目.md」与「项目/」合并为一个页面；隐藏目录、越界路径被忽略
    plan = (await _children(member, top["项目"]["id"]))["计划"]

    home_md = await _md(member, top["首页"]["id"])
    assert home_md.startswith("#知识库 #入门")
    assert f"[计划](/p/{plan['id']})" in home_md and "[[不存在]]" in home_md
    assert home_md.count("](/api/files/") == 2 and "# 首页" not in home_md
    assert home_md.count(f"/p/{plan['id']}") == 2  # [[计划]] 与相对路径链接 [细则](项目/计划.md)
    assert f"/p/{top['首页']['id']}" in await _md(member, plan["id"])
    assert "#项目" in await _md(member, top["项目"]["id"])

    files = (await member.get(f"/api/files/page/{top['首页']['id']}")).json()
    assert sorted(f["name"] for f in files) == ["logo.png", "示意图.png"]
    root_files = (await member.get(f"/api/files/page/{root['id']}")).json()
    assert [f["name"] for f in root_files] == ["说明.txt"]
    backlinks = (await member.get(f"/api/pages/{plan['id']}/backlinks")).json()["links"]
    assert [x["id"] for x in backlinks] == [top["首页"]["id"]]
    tags = {t["name"] for t in (await member.get("/api/tags")).json()}
    assert {"知识库", "入门", "项目"} <= tags


async def test_vault_import_rejects_bad_input(member):
    assert (await _import(member, b"not a zip")).status_code == 400
    assert (await _import(member, _zip({"a.txt": "no notes"}))).status_code == 400


async def test_vault_export_and_reimport(member):
    root = await _page(member, "手册")
    child = await _page(member, "安装", "第一步 #运维", parent_id=root)
    up = await member.post("/api/files", files={"file": ("架构图.png", _png(), "image/png")}, data={"page_id": root})
    image = up.json()
    await _write(member, root, f"见 [安装](/p/{child}) 与 $a^2$\n\n![架构图]({image['url']})")
    outside = await _page(member, "外部页面")
    await _write(member, child, f"参考 [外部页面](/p/{outside})", mode="append")

    resp = await member.get(f"/api/pages/{root}/export/vault")
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    names = set(zf.namelist())
    assert {"手册/手册.md", "手册/安装.md", "手册/attachments/架构图.png"} <= names
    home = zf.read("手册/手册.md").decode()
    assert home.startswith("---\ntitle: \"手册\"") and "[[安装]]" in home and "$a^2$" in home
    assert "![架构图](attachments/%E6%9E%B6%E6%9E%84%E5%9B%BE.png)" in home
    install = zf.read("手册/安装.md").decode()
    assert 'tags: ["运维"]' in install and f"[外部页面](/p/{outside})" in install  # 范围外的页面指回位面

    again = await _import(member, resp.content, name="手册.zip")
    assert again.status_code == 201, again.text
    new_root = again.json()
    kids = await _children(member, new_root["id"])
    assert set(kids) == {"安装"}  # 文件夹笔记「手册/手册.md」成为根页面本身
    new_md = await _md(member, new_root["id"])
    assert f"/p/{kids['安装']['id']}" in new_md and "](/api/files/" in new_md and "$a^2$" in new_md
    assert f"/p/{outside}" in await _md(member, kids["安装"]["id"])


async def test_database_vault_export(member):
    db = (await member.post("/api/pages", json={"title": "任务", "kind": "database"})).json()
    await member.post(f"/api/databases/{db['id']}/rows", json={"title": "写文档"})
    resp = await member.get(f"/api/pages/{db['id']}/export/vault")
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    names = set(zf.namelist())
    assert {"任务/任务.md", "任务/任务.csv", "任务/写文档.md"} <= names
    assert "[[写文档]]" in zf.read("任务/任务.md").decode()


async def test_markdown_convert(member):
    a = await _page(member, "目标页")
    nodes = (await member.post("/api/markdown/convert", json={"markdown": "见 [[目标页]] #标签 $x$"})).json()["nodes"]
    inline = nodes[0]["content"]
    assert {"type": "pageLink", "attrs": {"id": a, "title": "目标页"}} in inline
    assert any(n["type"] == "tag" for n in inline) and any(n["type"] == "mathInline" for n in inline)
