async def test_upload_and_download(member, anon):
    page = (await member.post("/api/pages", json={"title": "附件"})).json()
    resp = await member.post(
        "/api/files",
        files={"file": ("报告.pdf", b"%PDF-1.4 test", "application/pdf")},
        data={"page_id": page["id"]},
    )
    assert resp.status_code == 201, resp.text
    info = resp.json()
    assert info["size"] == 13
    assert info["url"] == f"/api/files/{info['id']}"

    got = await member.get(info["url"])
    assert got.status_code == 200
    assert got.content == b"%PDF-1.4 test"
    assert got.headers["content-type"] == "application/pdf"
    assert got.headers["content-disposition"].startswith("inline")

    assert (await anon.get(info["url"])).status_code == 401


async def test_html_is_never_served_inline(member):
    resp = await member.post("/api/files", files={"file": ("x.html", b"<script>alert(1)</script>", "text/html")})
    got = await member.get(resp.json()["url"])
    assert got.headers["content-type"] == "application/octet-stream"
    assert got.headers["content-disposition"].startswith("attachment")


async def test_missing_blob_returns_404(member):
    import os

    resp = await member.post("/api/files", files={"file": ("a.txt", b"hello", "text/plain")})
    info = resp.json()
    root = os.environ["STORAGE_LOCAL_DIR"]
    for dirpath, _, names in os.walk(root):
        for n in names:
            os.remove(os.path.join(dirpath, n))
    assert (await member.get(info["url"])).status_code == 404
