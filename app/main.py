"""智读伴侣：本地 Web 服务。"""
import asyncio
import hashlib
import json
import random
import re
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel

from . import book as bookfmt, covers, db, demo, douban, llm, providers, retrieval, weread
from .domains import BY_ID as DOMAIN_BY_ID, DOMAINS
from .epub import parse_epub

from .paths import APP_ROOT, DATA_DIR
STATIC = APP_ROOT / "static"
MAX_BOOK_CHARS = 700_000  # 约等于模型上下文的安全上限

app = FastAPI(title="智读伴侣")
db.init()
demo.seed_once(DATA_DIR)


# ---------------------------------------------------------------- 基础
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status():
    return llm.public_config()


# ---------------------------------------------------------------- 模型设置
@app.get("/api/settings")
def settings():
    return {"current": llm.public_config(), "providers": providers.public_list()}


class KeyIn(BaseModel):
    key: str = ""
    provider: str = ""


@app.post("/api/settings/detect")
def settings_detect(body: KeyIn):
    """只看 Key 的格式判断厂商，不联网。"""
    return providers.detect(body.key)


@app.post("/api/settings/verify")
def settings_verify(body: KeyIn):
    """把 Key 发给用户确认的那一家，拉模型列表，顺便验证 Key 是否有效。"""
    pid = body.provider
    if pid not in providers.PROVIDERS:
        raise HTTPException(400, "不支持的厂商")
    key = body.key.strip() or (llm._cfg()["key"] if llm._cfg()["provider"] == pid else "")
    if not key:
        raise HTTPException(400, "请先粘贴 API Key")
    try:
        models = providers.list_models(pid, key)
    except ValueError as e:
        raise HTTPException(400, str(e))
    cur = llm._cfg()
    default = cur["model"] if cur["provider"] == pid and cur["model"] in models else providers.pick_default_model(pid, models)
    return {"provider": pid, "models": models, "default": default, "verified": bool(models)}


class SettingsIn(BaseModel):
    provider: str
    model: str
    key: str = ""  # 留空 = 沿用原来的 Key


@app.post("/api/settings")
def settings_save(body: SettingsIn):
    if body.provider not in providers.PROVIDERS:
        raise HTTPException(400, "不支持的厂商")
    if not body.model.strip():
        raise HTTPException(400, "请选择模型")
    if not body.key.strip() and llm._cfg()["provider"] != body.provider:
        raise HTTPException(400, "换了厂商，需要粘贴这家的 API Key")
    llm.save_config(body.provider, body.model, body.key.strip() or None)
    return llm.public_config()


@app.get("/api/usage")
def usage():
    """Token 用量：正在进行的调用（实时估算）+ 今日 / 累计 + 最近的调用记录。"""
    return {"active": llm.active_calls(), **db.usage_summary()}


# ---------------------------------------------------------------- 封面代理
# 豆瓣图片有防盗链，浏览器直接引用会失败；由本地服务带上 Referer 去取，并缓存到硬盘
COVER_DIR = db.DATA_DIR / "covers"
COVER_DIR.mkdir(exist_ok=True)
COVER_HOSTS = ("doubanio.com", "covers.openlibrary.org", "archive.org",
               "weread.qq.com", "wfqqreader-1252317822.image.myqcloud.com")
DOMESTIC_COVER_HOSTS = ("doubanio.com", "weread.qq.com", "myqcloud.com")


@app.get("/api/cover")
async def cover(url: str):
    host = urlparse(url).hostname or ""
    if urlparse(url).scheme != "https" or not any(host == h or host.endswith("." + h) for h in COVER_HOSTS):
        raise HTTPException(400, "不支持的图片地址")
    path = COVER_DIR / (hashlib.sha1(url.encode()).hexdigest() + ".jpg")
    if not path.exists():
        douban = host.endswith("doubanio.com")
        domestic = any(host == h or host.endswith("." + h) for h in DOMESTIC_COVER_HOSTS)
        try:
            async with httpx.AsyncClient(
                trust_env=not domestic, timeout=15, follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0", **({"Referer": "https://book.douban.com/"} if douban else {})},
            ) as client:
                r = await client.get(url)
        except httpx.HTTPError:
            raise HTTPException(502, "封面获取失败")
        # 有的图床（如 res.weread.qq.com）把图片标成 application/octet-stream，按文件头判断
        if r.status_code != 200 or len(r.content) < 500 or not (
                r.headers.get("content-type", "").startswith("image/") or _image_type(r.content)):
            raise HTTPException(404, "没有封面")
        path.write_bytes(r.content)
    data = path.read_bytes()
    return Response(data, media_type=_image_type(data) or "image/jpeg", headers={"Cache-Control": "max-age=604800"})


def _image_type(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return ""


# ---------------------------------------------------------------- 豆瓣热门短评
COMMENT_DIR = db.DATA_DIR / "comments"
COMMENT_DIR.mkdir(exist_ok=True)
COMMENT_TTL = 7 * 86400  # 热评变化很慢，缓存一周


@app.get("/api/douban/comments")
async def douban_comments(url: str):
    m = re.fullmatch(r"https://book\.douban\.com/subject/(\d+)/?", url.strip())
    if not m:
        raise HTTPException(400, "不是豆瓣图书链接")
    sid = m.group(1)
    path = COMMENT_DIR / f"{sid}.json"
    if path.exists():
        cached = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - cached["fetched_at"] < COMMENT_TTL:
            return cached
    try:
        items = await douban.hot_comments(sid)
    except (douban.Blocked, httpx.HTTPError):
        if path.exists():  # 查不到新的，就先给旧的
            return json.loads(path.read_text(encoding="utf-8"))
        raise HTTPException(503, "豆瓣暂时限制了访问，过一会儿再看")
    data = {"sid": sid, "fetched_at": time.time(), "comments": items,
            "more_url": f"https://book.douban.com/subject/{sid}/comments/?sort=score&status=P"}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


# ---------------------------------------------------------------- 荐书
async def enrich_books(books: list[dict], on_progress=None):
    """评分、评价人数、封面、链接一律以豆瓣为准，不用模型的说法（原地修改）。"""
    infos = await douban.enrich(books, on_progress)
    for b, info in zip(books, infos):
        # True 查到 / False 豆瓣确实没有 / None 这次没查成功
        b["douban_found"] = None if info is None else bool(info)
        b.update({"douban_rating": "", "douban_votes": 0, "douban_url": "", "cover_url": ""})
        b.update(info or {})
    # 豆瓣没收录的（多为外文书），再去 Open Library 找封面
    missing = [b for b in books if not b["cover_url"]]
    if missing:
        for b, u in zip(missing, await covers.find_covers(missing)):
            b["cover_url"] = u


class RecommendIn(BaseModel):
    query: str


@app.post("/api/recommend")
async def recommend(body: RecommendIn):
    q = body.query.strip()
    if not q:
        raise HTTPException(400, "请输入你想读的主题")
    try:
        result = await asyncio.to_thread(llm.recommend, q)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    await enrich_books(result.get("books", []))
    sid = db.save_search(q, result)
    return {"id": sid, "query": q, "result": result}


TITLE_RE = re.compile(r'"title"\s*:\s*"((?:[^"\\]|\\.)+)"')


@app.post("/api/recommend/stream")
async def recommend_stream(body: RecommendIn):
    """和 /api/recommend 一样，但用 SSE 边做边汇报进度，让页面能展示搜索过程。"""
    q = body.query.strip()
    if not q:
        raise HTTPException(400, "请输入你想读的主题")
    if not llm.is_configured():
        raise HTTPException(400, "还没有配置大模型：点右上角的模型设置，粘贴你的 API Key")
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def emit(ev: dict):
        loop.call_soon_threadsafe(queue.put_nowait, ev)

    state = {"content": "", "titles": [], "thought": "", "last_flush": 0.0, "writing": False}

    def on_event(kind: str, text: str):
        if kind == "retry":
            state.update(content="", titles=[], writing=False)
            emit({"type": "retry"})
        elif kind == "reasoning":
            state["thought"] += text
            now = time.time()
            if now - state["last_flush"] > 0.4:  # 思考过程攒一攒再发，避免刷屏
                emit({"type": "thinking", "text": state["thought"]})
                state["thought"], state["last_flush"] = "", now
        else:
            if not state["writing"]:
                state["writing"] = True
                if state["thought"]:
                    emit({"type": "thinking", "text": state["thought"]})
                    state["thought"] = ""
                emit({"type": "stage", "stage": "write"})
            state["content"] += text
            titles = TITLE_RE.findall(state["content"])
            for t in titles[len(state["titles"]):]:
                emit({"type": "book", "title": t})
            state["titles"] = titles

    async def run():
        try:
            emit({"type": "stage", "stage": "think"})
            result = await asyncio.to_thread(llm.recommend, q, on_event)
            books = result.get("books", [])
            emit({"type": "stage", "stage": "douban", "total": len(books)})
            await enrich_books(books, lambda n: emit({"type": "douban", "done": n, "total": len(books)}))
            sid = db.save_search(q, result)
            emit({"type": "done", "data": {"id": sid, "query": q, "result": result}})
        except llm.LLMError as e:
            emit({"type": "error", "message": str(e)})
        except Exception as e:
            emit({"type": "error", "message": f"意外错误：{e}"})
        finally:
            emit(None)

    async def gen():
        task = asyncio.create_task(run())
        while True:
            ev = await queue.get()
            if ev is None:
                break
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        await task

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/searches")
def searches():
    return db.list_searches()


@app.get("/api/searches/{sid}")
def search_detail(sid: int):
    s = db.get_search(sid)
    if not s:
        raise HTTPException(404, "没有这条记录")
    return s


# ---------------------------------------------------------------- 书架
class BookIn(BaseModel):
    title: str
    author: str = ""
    original_title: str = ""
    year: str = ""
    cover_url: str = ""
    meta: dict = {}
    on_shelf: bool = True  # False：只是点进去看概览，不放上书架


@app.get("/api/books")
def books():
    reading = db.all_reading()
    out = db.list_books()
    for b in out:
        r = reading.get(b["id"])
        b["read_pct"] = r["pct"] if r else None
    return out


@app.post("/api/books")
async def add_book(body: BookIn):
    if not body.title.strip():
        raise HTTPException(400, "书名不能为空")
    existing = db.find_book(body.title.strip(), body.author.strip())
    if existing:
        if body.on_shelf and not existing["on_shelf"]:
            db.update_book(existing["id"], on_shelf=1)
            existing = db.get_book(existing["id"], with_digest=False)
        return existing
    if not body.meta.get("douban_url"):
        # 手动添加的书，也去豆瓣补上真实评分和封面
        info = (await douban.enrich([{"title": body.title, "author": body.author}]))[0]
        body.meta["douban_found"] = None if info is None else bool(info)
        if info:
            body.meta.update({k: v for k, v in info.items() if k != "cover_url"})
            body.cover_url = body.cover_url or info.get("cover_url", "")
    bid = db.add_book(
        body.title.strip(), body.author.strip(), body.original_title, body.year,
        body.meta, body.cover_url, on_shelf=body.on_shelf,
    )
    return db.get_book(bid, with_digest=False)


@app.get("/api/books/{bid}")
def book(bid: int):
    b = db.get_book(bid)
    if not b:
        raise HTTPException(404, "书架上没有这本书")
    r = db.get_reading(bid)
    if r and b["has_epub"]:
        data = bookfmt.load(bid)
        if data and r["ch"] < len(data["chapters"]):
            r["ch_title"] = data["chapters"][r["ch"]]["title"]
    b["reading"] = r
    return b


class BookPatch(BaseModel):
    status: str | None = None
    note: str | None = None
    on_shelf: bool | None = None


@app.patch("/api/books/{bid}")
def patch_book(bid: int, body: BookPatch):
    if not db.get_book(bid, with_digest=False):
        raise HTTPException(404, "书架上没有这本书")
    fields = body.model_dump(exclude_none=True)
    if "status" in fields and fields["status"] not in ("want", "reading", "done"):
        raise HTTPException(400, "状态不对")
    if "on_shelf" in fields:
        fields["on_shelf"] = int(fields["on_shelf"])
    db.update_book(bid, **fields)
    return db.get_book(bid, with_digest=False)


@app.delete("/api/books/{bid}")
def remove_book(bid: int):
    db.delete_book(bid)
    return {"ok": True}


def _save_epub_upload(file: UploadFile) -> dict:
    if not (file.filename or "").lower().endswith(".epub"):
        raise HTTPException(400, "只支持 .epub 文件")
    with tempfile.NamedTemporaryFile(suffix=".epub", delete=False) as tmp:
        tmp.write(file.file.read())
        tmp_path = tmp.name
    try:
        parsed = parse_epub(tmp_path)
    except Exception as e:  # ebooklib 对坏文件会抛各种异常
        raise HTTPException(400, f"EPUB 解析失败：{e}")
    finally:
        Path(tmp_path).unlink(missing_ok=True)
    if parsed["chars"] < 500:
        raise HTTPException(400, "没能从这个 EPUB 里读出正文（可能有 DRM 加密或是纯图片）")
    if parsed["chars"] > MAX_BOOK_CHARS:
        raise HTTPException(
            400, f"这本书正文约 {parsed['chars'] // 10000} 万字，超过一次能处理的上限（约 70 万字）"
        )
    return parsed


@app.post("/api/books/{bid}/epub")
def upload_epub(bid: int, file: UploadFile = File(...)):
    if not db.get_book(bid, with_digest=False):
        raise HTTPException(404, "书架上没有这本书")
    parsed = _save_epub_upload(file)
    bookfmt.save(bid, parsed["book"])
    db.update_book(bid, has_epub=1, epub_chars=parsed["chars"])
    return db.get_book(bid, with_digest=False)


@app.post("/api/books/import-epub")
def import_epub(file: UploadFile = File(...)):
    parsed = _save_epub_upload(file)
    title = parsed["title"] or Path(file.filename).stem
    existing = db.find_book(title, parsed["author"])
    bid = existing["id"] if existing else db.add_book(title, parsed["author"])
    bookfmt.save(bid, parsed["book"])
    db.update_book(bid, has_epub=1, epub_chars=parsed["chars"], on_shelf=1)
    return db.get_book(bid, with_digest=False)


# ---------------------------------------------------------------- 分层解读
def _digest_worker(bid: int):
    b = db.get_book(bid, with_digest=False)
    text = None
    if b["has_epub"]:
        p = db.epub_text_path(bid)
        text = p.read_text(encoding="utf-8") if p.exists() else None
    try:
        digest = llm.generate_digest(b["title"], b["author"], text, ref=bid)
        db.update_book(
            bid, digest_status="ready", digest_json=json.dumps(digest, ensure_ascii=False),
            digest_source="epub" if text else "knowledge", digest_error="",
        )
    except llm.LLMError as e:
        db.update_book(bid, digest_status="error", digest_error=str(e))
    except Exception as e:  # 后台线程里兜底，避免永远停在"生成中"
        db.update_book(bid, digest_status="error", digest_error=f"意外错误：{e}")


# ---------------------------------------------------------------- 读原文
class ProgressIn(BaseModel):
    ch: int | None = None  # 不带位置：只累计阅读时长（比如从链接跳进来看了一眼，不改上次读到的地方）
    b: int = 0
    pct: float = 0
    seconds: int = 0


@app.get("/api/books/{bid}/text")
def book_text(bid: int):
    b = db.get_book(bid, with_digest=False)
    if not b:
        raise HTTPException(404, "书不存在")
    data = bookfmt.load(bid) if b["has_epub"] else None
    if not data:
        raise HTTPException(404, "这本书还没有导入原文")
    return {"id": bid, "title": b["title"], "author": b["author"], **data, "reading": db.get_reading(bid)}


@app.put("/api/books/{bid}/progress")
def save_progress(bid: int, body: ProgressIn):
    if not db.get_book(bid, with_digest=False):
        raise HTTPException(404, "书不存在")
    if body.ch is None:
        db.add_reading_time(bid, body.seconds)
    else:
        db.save_reading(bid, body.ch, body.b, body.pct, body.seconds)
    return db.get_reading(bid)


_links_cache: dict[int, tuple] = {}


@app.get("/api/books/{bid}/digest-links")
def digest_links(bid: int):
    """给解读里的每一块内容找到原文位置，页面上显示成「原文」链接。纯本地检索，不调用大模型。"""
    b = db.get_book(bid)
    if not b or not b["has_epub"] or not b.get("digest"):
        return {}
    data = bookfmt.load(bid)
    if not data:
        return {}
    key = (b["updated_at"], id(data))
    hit = _links_cache.get(bid)
    if hit and hit[0] == key:
        return hit[1]
    d = b["digest"]
    loc = lambda text, verbatim=False: retrieval.locate(bid, text or "", verbatim)  # noqa: E731
    out = {
        "logic_flow": [loc(f"{s.get('point', '')} {s.get('reasoning', '')}") for s in d.get("logic_flow") or []],
        "key_ideas": [{"idea": loc(f"{it.get('idea', '')} {it.get('how_derived', '')}"), "story": loc(it.get("story"))}
                      for it in d.get("key_ideas") or []],
        "chapters": [retrieval.locate_chapter(bid, c.get("title", "")) or loc(f"{c.get('title', '')} {c.get('gist', '')}")
                     for c in d.get("chapters") or []],
        "quotes": [loc(q.get("text"), True) for q in d.get("quotes") or []],
    }
    _links_cache[bid] = (key, out)
    return out


# ---------------------------------------------------------------- 和书对话
class ChatIn(BaseModel):
    question: str
    quote: str = ""
    quote_src: str = "digest"  # digest：选自解读；book：选自原文


CHAT_HISTORY_TURNS = 6  # 带上最近几轮对话，让追问能接上


@app.get("/api/books/{bid}/chat")
def chat_history(bid: int):
    if not db.get_book(bid, with_digest=False):
        raise HTTPException(404, "书不存在")
    return db.list_chat(bid)


@app.delete("/api/books/{bid}/chat")
def chat_clear(bid: int):
    db.clear_chat(bid)
    return {"ok": True}


@app.post("/api/books/{bid}/chat/stream")
async def chat_stream(bid: int, body: ChatIn):
    """在原文里检索相关片段，再让模型据此回答；SSE 推送 sources / thinking / delta / done / error。"""
    b = db.get_book(bid, with_digest=False)
    if not b:
        raise HTTPException(404, "书不存在")
    question = body.question.strip()[:2000]
    quote = body.quote.strip()[:1500]
    if not question:
        raise HTTPException(400, "请输入你的问题")
    if not llm.is_configured():
        raise HTTPException(400, "还没有配置大模型：点右上角的模型设置，粘贴你的 API Key")

    past = db.list_chat(bid)[-CHAT_HISTORY_TURNS * 2:]
    history = [{"role": m["role"], "content": (f"（针对选中的「{m['quote']}」）" if m["quote"] else "") + m["content"]}
               for m in past]
    has_epub = bool(b["has_epub"]) and db.epub_text_path(bid).exists()
    recent_q = " ".join(m["content"] for m in past if m["role"] == "user")[-400:]
    passages = await asyncio.to_thread(retrieval.find_passages, bid, question, quote, recent_q) if has_epub else []

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def emit(ev):
        loop.call_soon_threadsafe(queue.put_nowait, ev)

    state = {"thought": 0, "last": 0.0, "writing": False}

    def on_event(kind: str, text: str):
        if kind == "retry":
            state["writing"] = False
            emit({"type": "retry"})
        elif kind == "reasoning":
            state["thought"] += len(text)
            now = time.time()
            if now - state["last"] > 0.5:
                emit({"type": "thinking", "chars": state["thought"]})
                state["last"] = now
        else:
            state["writing"] = True
            emit({"type": "delta", "text": text})

    async def run():
        try:
            emit({"type": "sources", "has_epub": has_epub, "passages": passages})
            answer = await asyncio.to_thread(
                llm.chat_book, b["title"], b["author"], history, question, quote, passages, has_epub, on_event, bid,
                body.quote_src == "book")
            db.add_chat(bid, "user", question, ("【原文】" if body.quote_src == "book" and quote else "") + quote)  # 成功了才存
            mid = db.add_chat(bid, "assistant", answer, "", passages)
            emit({"type": "done", "id": mid, "text": answer})
        except llm.LLMError as e:
            emit({"type": "error", "message": str(e)})
        except Exception as e:
            emit({"type": "error", "message": f"意外错误：{e}"})
        finally:
            emit(None)

    async def gen():
        t = asyncio.create_task(run())
        while True:
            ev = await queue.get()
            if ev is None:
                break
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        await t

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.post("/api/books/{bid}/digest")
def start_digest(bid: int):
    b = db.get_book(bid, with_digest=False)
    if not b:
        raise HTTPException(404, "书架上没有这本书")
    if b["digest_status"] == "generating":
        return b
    if not llm.is_configured():
        raise HTTPException(400, "还没有配置大模型：点右上角的模型设置，粘贴你的 API Key")
    db.update_book(bid, digest_status="generating", digest_error="")
    if b["status"] == "want" and b["on_shelf"]:
        db.update_book(bid, status="reading")
    threading.Thread(target=_digest_worker, args=(bid,), daemon=True).start()
    return db.get_book(bid, with_digest=False)


@app.get("/api/review")
def review():
    """每日回顾：从已解读的书里挑一个观点，或者从微信读书里你划过的句子里挑一句，同一天固定不变。"""
    pool, marks = [], []
    for b in db.list_books():
        if b["digest_status"] == "ready":
            full = db.get_book(b["id"])
            for idea in (full.get("digest") or {}).get("key_ideas", []):
                pool.append({"book_id": b["id"], "book_title": b["title"], "idea": idea})
        if b.get("weread_id"):
            for n in db.list_weread_notes(b["id"]):
                text = (n["mark_text"] or "").strip()
                if 6 <= len(text) <= 400:
                    marks.append({"book_id": b["id"], "book_title": b["title"], "kind": "weread", "idea": {
                        "title": n["chapter_title"] or "你在微信读书划过的一句", "idea": text,
                        "hook": (n["content"] or "").strip()}})
    rnd = random.Random(time.strftime("%Y-%m-%d"))
    if marks and (not pool or rnd.random() < 0.5):
        pool = marks
    return rnd.choice(pool) if pool else None


# ---------------------------------------------------------------- 微信读书
@app.get("/api/weread")
def weread_status():
    return weread.status()


class WereadKeyIn(BaseModel):
    key: str


@app.post("/api/weread/key")
def weread_connect(body: WereadKeyIn):
    key = body.key.strip()
    if not key:
        raise HTTPException(400, "请粘贴微信读书的 API Key")
    if not key.startswith("wrk-"):
        raise HTTPException(400, "这不像微信读书的 API Key（应该以 wrk- 开头）")
    try:
        info = weread.verify(key)
    except weread.WereadError as e:
        raise HTTPException(400, str(e))
    weread.save_key(key)
    return {**weread.status(), "verify": info}


@app.delete("/api/weread/key")
def weread_disconnect():
    weread.save_key(None)
    return weread.status()


@app.post("/api/weread/sync")
def weread_sync():
    try:
        weread.start_sync()
    except weread.WereadError as e:
        raise HTTPException(400, str(e))
    return weread.status()


@app.get("/api/books/{bid}/weread-notes")
def weread_notes(bid: int):
    return db.list_weread_notes(bid)


# ---------------------------------------------------------------- 领域书单
DOMAIN_FIRST_COUNT = 12
DOMAIN_MORE_COUNT = 6
_llm_slots = threading.Semaphore(3)   # 同时最多跑 3 个领域，避免触发 GLM 限流
_douban_lock = threading.Lock()       # 豆瓣一次只查一个领域，避免请求太密被拦


def _domain_worker(did: str, more: bool):
    d = DOMAIN_BY_ID[did]
    old = db.get_domain_list(did)["result"] if more else None
    try:
        with _llm_slots:
            exclude = [b["title"] for b in old["books"]] if old else None
            res = llm.domain_books(d["name"], d["focus"], DOMAIN_MORE_COUNT if old else DOMAIN_FIRST_COUNT, exclude,
                                   ref=did)
        seen = {douban._norm(t) for t in (exclude or [])}
        new_books = []
        for b in res["books"]:
            k = douban._norm(b["title"])
            if b["title"] and k not in seen:
                seen.add(k)
                new_books.append(b)
        # 防止回答不完整时把残缺书单存下来
        complete = [b for b in new_books if b["author"] and b["reason"]]
        if len(complete) < (2 if old else 5):
            raise llm.LLMError(f"模型这次只返回了 {len(complete)} 本完整的书，请重试")
        new_books = complete
        # 上次没查成功豆瓣的书，顺便再查一次
        retry = [b for b in (old["books"] if old else []) if b.get("douban_found") is None]
        with _douban_lock:
            asyncio.run(enrich_books(new_books + retry))
            if old:
                old["books"].extend(new_books)
                subs = old.get("subfields", [])
                old["subfields"] = subs + [s for s in res["subfields"] if s not in subs]
                res = old
            else:
                res["books"] = new_books
            db.set_domain_list(did, "ready", res)
    except llm.LLMError as e:
        db.set_domain_list(did, "ready" if old else "error", error=str(e))
    except Exception as e:  # 后台线程兜底，避免永远停在"生成中"
        db.set_domain_list(did, "ready" if old else "error", error=f"意外错误：{e}")


_douban_retry_at: dict[str, float] = {}
DOUBAN_RETRY_GAP = 600  # 同一个领域至少隔 10 分钟才再去豆瓣补查


def _refresh_douban(did: str):
    """补查上次没查成功豆瓣的书（豆瓣限流时会查不到，过一阵再查就好）。"""
    try:
        with _douban_lock:
            dl = db.get_domain_list(did)
            if dl["status"] != "ready" or not dl["result"]:
                return
            res = dl["result"]
            todo = [b for b in res["books"] if b.get("douban_found") is None]
            if todo:
                asyncio.run(enrich_books(todo))
                db.set_domain_list(did, "ready", res)
    except Exception:
        pass  # 补查失败无所谓，下次打开再试


def _domain_summary(d: dict) -> dict:
    dl = db.get_domain_list(d["id"])
    books = (dl["result"] or {}).get("books", [])
    return {
        **{k: d[k] for k in ("id", "mark", "name", "tagline")},
        "status": dl["status"], "error": dl["error"], "count": len(books),
        "covers": [{"title": b["title"], "author": b["author"], "cover_url": b.get("cover_url", "")} for b in books[:4]],
    }


@app.get("/api/domains")
def domains():
    return [_domain_summary(d) for d in DOMAINS]


@app.get("/api/domains/{did}")
def domain_detail(did: str):
    d = DOMAIN_BY_ID.get(did)
    if not d:
        raise HTTPException(404, "没有这个领域")
    dl = db.get_domain_list(did)
    if dl["status"] == "ready" and dl["result"] and any(
        b.get("douban_found") is None for b in dl["result"]["books"]
    ) and time.time() - _douban_retry_at.get(did, 0) > DOUBAN_RETRY_GAP:
        _douban_retry_at[did] = time.time()
        threading.Thread(target=_refresh_douban, args=(did,), daemon=True).start()
    return {**{k: d[k] for k in ("id", "mark", "name", "tagline", "focus")}, **dl}


class DomainGenIn(BaseModel):
    more: bool = False  # True：在现有书单基础上再推荐几本


@app.post("/api/domains/{did}/generate")
def domain_generate(did: str, body: DomainGenIn):
    if did not in DOMAIN_BY_ID:
        raise HTTPException(404, "没有这个领域")
    if not llm.is_configured():
        raise HTTPException(400, "还没有配置大模型：点右上角的模型设置，粘贴你的 API Key")
    dl = db.get_domain_list(did)
    if dl["status"] != "generating":
        more = body.more and bool(dl["result"])
        db.set_domain_list(did, "generating")
        threading.Thread(target=_domain_worker, args=(did, more), daemon=True).start()
    return domain_detail(did)


app.mount("/static", StaticFiles(directory=STATIC), name="static")
