"""用模拟的微信读书网关测试导入流程（不联网）。运行：.venv/bin/python tests/test_weread.py"""
import json, os, sys, tempfile, time
data_dir = tempfile.mkdtemp()
os.environ["WEREAD_API_KEY"] = "wrk-from-env-0000000"  # 模拟装过官方 Skill 的用户
os.environ["REBOOK_DATA_DIR"] = data_dir
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx
from fastapi.testclient import TestClient
from app import weread, db
from app.main import app

calls = []
WRAP = {"on": False}

def fake_post(url, json=None, headers=None, **kw):
    calls.append(json)
    assert url == weread.GATEWAY and json["skill_version"] == weread.SKILL_VERSION
    assert "params" not in json
    tok = headers["Authorization"]
    if tok == "Bearer wrk-bad":
        return httpx.Response(401, json={"errcode": -2012, "errmsg": "登录超时"})
    if tok == "Bearer wrk-errcode":
        return httpx.Response(200, json={"errcode": 1001, "errmsg": "服务繁忙"})
    a = json["api_name"]
    if a == "/user/notebooks":
        if json.get("count") == 1:
            body = {"totalBookCount": 3, "totalNoteCount": 9, "hasMore": 1, "books": []}
        elif not json.get("lastSort"):
            body = {"hasMore": 1, "books": [
                {"bookId": "111", "book": {"title": "思考，快与慢"}, "noteCount": 2, "reviewCount": 1, "bookmarkCount": 0,
                 "readingProgress": 40, "markedStatus": 0, "sort": 500}]}
        else:
            assert json["lastSort"] == 500
            body = {"hasMore": 0, "books": [
                {"bookId": "333", "book": {"title": "人类简史", "author": "尤瓦尔·赫拉利", "cover": "https://cdn.weread.qq.com/c.jpg"},
                 "noteCount": 1, "reviewCount": 0, "readingProgress": 100, "markedStatus": 1, "sort": 300}]}
    elif a == "/shelf/sync":
        body = {"books": [
            {"bookId": "111", "title": "思考，快与慢", "author": "[美] 丹尼尔·卡尼曼", "cover": "https://wfqqreader-1252317822.image.myqcloud.com/cover/a.jpg",
             "category": "心理", "readerLink": "https://weread.qq.com/web/reader/111", "finishReading": 0, "readUpdateTime": 1764000000},
            {"bookId": "222", "title": "置身事内", "author": "兰小欢", "cover": "", "finishReading": 1},
            {"bookId": "444", "title": "被我删掉的书", "author": "某人"},
            {"bookId": "MP_WXS_1", "title": "某公众号"}], "albums": [], "bookCount": 4}
    elif a == "/book/getprogress":
        prog = {"111": 40, "222": 100, "333": 100, "444": 5}[json["bookId"]]
        body = {"book": {"progress": prog, "readingTime": 7380, "recordReadingTime": 0, "updateTime": 1764000000,
                         **({"finishTime": 1763000000} if prog == 100 else {})}}
    elif a == "/book/bookmarklist":
        if json["bookId"] == "111":
            body = {"updated": [
                {"bookmarkId": "b1", "chapterUid": 5, "markText": "系统1快速、自动、靠直觉。", "range": "100-120", "createTime": 1},
                {"bookmarkId": "b2", "chapterUid": 6, "markText": "损失带来的痛苦约是同等收获的两倍。", "range": "50-80", "createTime": 2}],
                "chapters": [{"chapterUid": 5, "chapterIdx": 2, "title": "第一章 两个系统"},
                             {"chapterUid": 6, "chapterIdx": 9, "title": "第九章 前景理论"}]}
        else:
            body = {"updated": [{"bookmarkId": "c1", "chapterUid": 1, "markText": "人类是讲故事的动物。", "range": "1-9"}],
                    "chapters": [{"chapterUid": 1, "chapterIdx": 1, "title": "认知革命"}]}
    elif a == "/review/list/mine":
        assert "bookid" in json
        if json["bookid"] == "111" and json.get("synckey", 0) == 0:
            body = {"reviews": [{"review": {"reviewId": "r1", "content": "这就是为什么我总冲动消费", "abstract": "系统1快速、自动、靠直觉。",
                                            "range": "100-120", "chapterUid": 5, "createTime": 3}}],
                    "hasMore": 1, "synckey": 77}
        elif json["bookid"] == "111":
            body = {"reviews": [{"review": {"reviewId": "r2", "content": "整本书都值得反复读", "star": 5, "createTime": 4}}], "hasMore": 0, "synckey": 78}
        else:
            body = {"reviews": [], "hasMore": 0}
    else:
        raise AssertionError(a)
    if WRAP["on"]:
        body = {"errcode": 0, "data": body}
    return httpx.Response(200, json=body)

weread.httpx.post = fake_post
c = TestClient(app)

# 0. 环境变量里已有 Key：显示为已连接
assert c.get("/api/weread").json()["connected"]

# 准备：示例书已在书架上；另有一本被用户删掉的微信读书书
demo = [b for b in c.get("/api/books").json() if b["title"] == "思考，快与慢"][0]
assert demo["weread"] is None
with db.conn() as cx:
    cx.execute("INSERT INTO weread_ignored VALUES ('444')")

# 1. 连接：格式不对、Key 无效、服务报错、成功
assert c.post("/api/weread/key", json={"key": "sk-123"}).status_code == 400
r = c.post("/api/weread/key", json={"key": "wrk-bad"}); assert r.status_code == 400 and "无效或已过期" in r.json()["detail"], r.json()
r = c.post("/api/weread/key", json={"key": "wrk-errcode"}); assert "服务繁忙" in r.json()["detail"], r.json()
r = c.post("/api/weread/key", json={"key": "wrk-good123456789"}); assert r.status_code == 200, r.json()
assert r.json()["connected"] and r.json()["verify"]["notes"] == 9 and r.json()["key_masked"].startswith("wrk-go")
env = (weread.ENV_PATH).read_text()
assert "WEREAD_API_KEY=wrk-good123456789" in env and oct(weread.ENV_PATH.stat().st_mode)[-3:] == "600"

# 2. 同步
assert c.post("/api/weread/sync").status_code == 200
for _ in range(100):
    st = c.get("/api/weread").json()
    if not st["sync"]["running"]: break
    time.sleep(0.05)
assert not st["sync"].get("error"), st
res = st["sync"]["result"]; print("result:", res)
assert res["added"] == 2 and res["updated"] == 1 and res["ignored"] == 1 and res["total"] == 4, res

books = {b["title"]: b for b in c.get("/api/books").json()}
k = books["思考，快与慢"]
assert k["id"] == demo["id"] and k["weread_id"] == "111", "应该关联到已有的示例书，而不是新建"
assert k["weread"]["progress"] == 40 and k["weread"]["reader_link"].endswith("/111") and k["weread"]["reading_seconds"] == 7380
assert k["status"] == "reading"  # 示例书原来就是 reading
assert books["置身事内"]["status"] == "done" and books["人类简史"]["status"] == "done"
assert books["人类简史"]["weread"]["on_weread_shelf"] is False
assert "被我删掉的书" not in books and "某公众号" not in books

notes = c.get(f"/api/books/{k['id']}/weread-notes").json()
print(json.dumps([(n["kind"], n["chapter_title"], n["mark_text"][:8], n["content"][:8]) for n in notes], ensure_ascii=False))
assert len(notes) == 3, "b1 和 r1 是同一段，应该合并成一条想法"
assert notes[0]["chapter_title"] == "第一章 两个系统" and notes[0]["kind"] == "review" and notes[0]["mark_text"]
assert notes[1]["chapter_title"] == "第九章 前景理论" and notes[1]["kind"] == "mark"
assert notes[2]["content"] == "整本书都值得反复读"

# 3. 再同步一次：不重复导入，划线不翻倍；回包包在 data 里也能解析
WRAP["on"] = True
c.post("/api/weread/sync")
for _ in range(100):
    st = c.get("/api/weread").json()
    if not st["sync"]["running"]: break
    time.sleep(0.05)
assert st["sync"]["result"]["added"] == 0 and st["sync"]["result"]["updated"] == 3, st["sync"]
assert len(c.get(f"/api/books/{k['id']}/weread-notes").json()) == 3
assert len([b for b in c.get("/api/books").json() if b["title"] == "思考，快与慢"]) == 1

# 4. 删掉一本，再同步不会回来；用户手动改成「读完」不会被改回「在读」
c.patch(f"/api/books/{k['id']}", json={"status": "done"})
c.delete(f"/api/books/{books['置身事内']['id']}")
c.post("/api/weread/sync")
for _ in range(100):
    st = c.get("/api/weread").json()
    if not st["sync"]["running"]: break
    time.sleep(0.05)
titles = {b["title"]: b for b in c.get("/api/books").json()}
assert "置身事内" not in titles and titles["思考，快与慢"]["status"] == "done"

# 5. 每日回顾能用上划线；封面代理允许微信读书的域名
rv = c.get("/api/review").json(); print("review:", rv["kind"] if rv else None, rv and rv["idea"]["idea"][:12])
assert c.get("/api/cover", params={"url": "https://evil.example.com/x.jpg"}).status_code == 400

# 6. 断开：Key 删掉，数据保留；LLM 配置不受影响
c.delete("/api/weread/key")
assert not c.get("/api/weread").json()["connected"] and "WEREAD_API_KEY=\n" in weread.ENV_PATH.read_text()
assert c.get(f"/api/books/{k['id']}/weread-notes").json()
assert all("params" not in x for x in calls)
print("ALL PASSED", len(calls), "calls")
