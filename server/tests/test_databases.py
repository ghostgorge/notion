"""数据库：字段、记录、视图、导入导出。"""

import io

from helpers import user_id


async def _db(client, **kw):
    page = (await client.post("/api/pages", json={"kind": "database", "title": "需求池", **kw})).json()
    return page, (await client.get(f"/api/databases/{page['id']}")).json()


async def test_create_database_defaults(member):
    page, db = await _db(member)
    assert page["kind"] == "database"
    names = [p["name"] for p in db["schema"]["properties"]]
    assert names == ["名称", "状态", "负责人", "日期"]
    assert [v["type"] for v in db["views"]] == ["table"]
    assert db["rows"] == [] and db["my_level"] in ("edit", "full")


async def test_rows_crud_and_validation(member):
    page, db = await _db(member)
    status = db["schema"]["properties"][1]
    owner = db["schema"]["properties"][2]
    date = db["schema"]["properties"][3]
    me = await user_id(member)
    resp = await member.post(
        f"/api/databases/{page['id']}/rows",
        json={"title": "登录页", "properties": {status["id"]: status["options"][1]["id"], owner["id"]: [me], date["id"]: "2026-03-01", "unknown": 1}},
    )
    assert resp.status_code == 201, resp.text
    row = resp.json()
    assert row["properties"] == {status["id"]: status["options"][1]["id"], owner["id"]: [me], date["id"]: "2026-03-01"}

    bad = await member.patch(f"/api/rows/{row['id']}", json={"properties": {date["id"]: "明天"}})
    assert bad.status_code == 400
    bad = await member.patch(f"/api/rows/{row['id']}", json={"properties": {status["id"]: "o_nope"}})
    assert bad.status_code == 400

    ok = (await member.patch(f"/api/rows/{row['id']}", json={"title": "登录页改版", "properties": {date["id"]: None}})).json()
    assert ok["title"] == "登录页改版" and ok["properties"][date["id"]] is None

    second = (await member.post(f"/api/databases/{page['id']}/rows", json={"title": "首页"})).json()
    # 拖动排序：把第二条放到第一条之前
    await member.patch(f"/api/rows/{second['id']}", json={"before_id": row["id"]})
    rows = (await member.get(f"/api/databases/{page['id']}")).json()["rows"]
    assert [r["title"] for r in rows] == ["首页", "登录页改版"]

    # 记录本身是页面，可打开，带有数据库的字段定义；不出现在页面树
    detail = (await member.get(f"/api/pages/{row['id']}")).json()
    assert detail["kind"] == "row" and detail["db_schema"]["properties"][0]["id"] == "title"
    assert row["id"] not in {p["id"] for p in (await member.get("/api/pages")).json()}

    dup = (await member.post(f"/api/rows/{row['id']}/duplicate")).json()
    assert dup["title"] == "登录页改版" and dup["id"] != row["id"]

    version = (await member.get(f"/api/databases/{page['id']}/version")).json()["version"]
    await member.delete(f"/api/rows/{second['id']}")
    assert (await member.get(f"/api/databases/{page['id']}/version")).json()["version"] != version
    assert len((await member.get(f"/api/databases/{page['id']}")).json()["rows"]) == 2


async def test_schema_and_views(member):
    page, db = await _db(member)
    props = db["schema"]["properties"]
    props.append({"name": "工时", "type": "number"})
    props.append({"name": "总价", "type": "formula", "expression": 'prop("工时") * 100'})
    resp = await member.put(f"/api/databases/{page['id']}/schema", json={"properties": props})
    assert resp.status_code == 200, resp.text
    schema = resp.json()["schema"]
    assert schema["properties"][-2]["id"].startswith("p_")

    no_title = [p for p in schema["properties"] if p["type"] != "title"]
    assert (await member.put(f"/api/databases/{page['id']}/schema", json={"properties": no_title})).status_code == 400
    bad_rel = schema["properties"] + [{"name": "关联", "type": "relation", "database_id": page["parent_id"] or "00000000-0000-0000-0000-000000000000"}]
    assert (await member.put(f"/api/databases/{page['id']}/schema", json={"properties": bad_rel})).status_code == 400

    view = (await member.post(f"/api/databases/{page['id']}/views", json={"name": "看板", "type": "board", "config": {"group_by": schema["properties"][1]["id"]}})).json()
    assert view["type"] == "board"
    upd = (await member.patch(f"/api/views/{view['id']}", json={"config": {"filters": [{"property": "title", "op": "contains", "value": "a"}]}})).json()
    assert upd["config"]["filters"][0]["op"] == "contains"
    views = (await member.get(f"/api/databases/{page['id']}")).json()["views"]
    assert [v["name"] for v in views] == ["表格", "看板"]
    await member.delete(f"/api/views/{view['id']}")
    assert (await member.delete(f"/api/views/{views[0]['id']}")).status_code == 400  # 至少保留一个


async def test_relation_and_related_rows(member):
    people, _ = await _db(member, title="客户")
    await member.post(f"/api/databases/{people['id']}/rows", json={"title": "甲公司"})
    orders, db = await _db(member, title="订单")
    props = db["schema"]["properties"] + [{"id": "p_rel", "name": "客户", "type": "relation", "database_id": people["id"]}]
    props.append({"id": "p_roll", "name": "客户数", "type": "rollup", "relation": "p_rel", "target": "title", "fn": "count"})
    resp = await member.put(f"/api/databases/{orders['id']}/schema", json={"properties": props})
    assert resp.status_code == 200, resp.text
    full = (await member.get(f"/api/databases/{orders['id']}")).json()
    rel = full["related"]["p_rel"]
    assert rel["title"] == "客户" and rel["rows"][0]["title"] == "甲公司"


async def test_viewer_cannot_edit_database(member, other):
    page, db = await _db(member, private=True)
    oid = await user_id(other)
    await member.put(f"/api/pages/{page['id']}/sharing", json={"mode": "custom", "entries": [{"subject_type": "user", "subject_id": oid, "level": "view"}]})
    assert (await other.get(f"/api/databases/{page['id']}")).json()["my_level"] == "view"
    assert (await other.post(f"/api/databases/{page['id']}/rows", json={"title": "x"})).status_code == 403
    row = (await member.post(f"/api/databases/{page['id']}/rows", json={"title": "a"})).json()
    assert (await other.patch(f"/api/rows/{row['id']}", json={"title": "b"})).status_code == 403


async def test_export_and_import_table(member):
    page, db = await _db(member, title="名单")
    status = db["schema"]["properties"][1]
    await member.post(f"/api/databases/{page['id']}/rows", json={"title": "张三", "properties": {status["id"]: status["options"][2]["id"]}})
    csv_resp = await member.get(f"/api/databases/{page['id']}/export", params={"format": "csv"})
    text = csv_resp.content.decode("utf-8-sig")
    assert text.splitlines()[0] == "名称,状态,负责人,日期"
    assert "张三,已完成" in text
    xlsx = await member.get(f"/api/databases/{page['id']}/export", params={"format": "xlsx"})
    assert xlsx.content[:2] == b"PK"

    data = "姓名,部门,年龄,入职日期,在职,主页\n张三,研发,30,2024/1/5,是,https://a.example\n李四,研发,28,2023-07-01,否,https://b.example\n王五,市场,35,2022-03-15,是,https://c.example\n"
    resp = await member.post("/api/import", files={"file": ("员工.csv", data.encode("gb18030"), "text/csv")})
    assert resp.status_code == 201, resp.text
    imported = (await member.get(f"/api/databases/{resp.json()['id']}")).json()
    assert imported["page"]["title"] == "员工"
    types = {p["name"]: p["type"] for p in imported["schema"]["properties"]}
    assert types == {"姓名": "title", "部门": "select", "年龄": "number", "入职日期": "date", "在职": "checkbox", "主页": "url"}
    by_name = {p["name"]: p["id"] for p in imported["schema"]["properties"]}
    first = imported["rows"][0]
    assert first["title"] == "张三"
    assert first["properties"][by_name["入职日期"]] == "2024-01-05"
    assert first["properties"][by_name["年龄"]] == 30 and first["properties"][by_name["在职"]] is True

    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["任务", "标签"])
    wb.active.append(["写文档", "文档, 紧急"])
    wb.active.append(["修复", "缺陷"])
    wb.active.append(["评审", "文档"])
    buf = io.BytesIO()
    wb.save(buf)
    resp = await member.post("/api/import", files={"file": ("任务.xlsx", buf.getvalue(), "application/octet-stream")})
    tasks = (await member.get(f"/api/databases/{resp.json()['id']}")).json()
    tag = tasks["schema"]["properties"][1]
    assert tag["type"] == "multi_select" and [o["name"] for o in tag["options"]] == ["文档", "紧急", "缺陷"]
    assert len(tasks["rows"][0]["properties"][tag["id"]]) == 2
