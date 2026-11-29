"""微信读书：用官方开放的 Agent API 导入书架、阅读进度、划线和想法。

- 接口文档：https://github.com/Tencent/WeChatReading （Apache-2.0）
- 用户在 https://weread.qq.com/r/weread-skills 用微信扫码，拿到 wrk- 开头的 API Key，
  粘贴到「微信读书」设置里。Key 和 LLM 的 Key 一样，只存在本机的 .env 里。
- 接口只给书籍信息、进度、划线和想法，拿不到书的正文。
"""
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import httpx

from . import db
from .db import DATA_DIR
from .llm import ENV_PATH

GATEWAY = "https://i.weread.qq.com/api/agent/gateway"
SKILL_VERSION = "1.0.6"
KEY_PAGE = "https://weread.qq.com/r/weread-skills"
STATE_PATH = DATA_DIR / "weread_state.json"
ENV_KEY = "WEREAD_API_KEY"


class WereadError(Exception):
    pass


# ---------------------------------------------------------------- Key
def get_key() -> str:
    """配置文件里有这一行就以它为准（空值表示用户断开了连接）；没有才看环境变量
    （装过微信读书官方 Skill 的人，终端里可能已经有 WEREAD_API_KEY）。"""
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(ENV_KEY + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return os.environ.get(ENV_KEY, "").strip()


def save_key(key: str | None):
    """保存 Key（None 表示断开连接：写一个空值，环境变量里的 Key 也不再使用）。.env 里的其他配置保留。"""
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    lines = [ln for ln in lines if not ln.strip().startswith(ENV_KEY + "=")]
    lines.append(f"{ENV_KEY}={(key or '').strip()}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ENV_PATH.chmod(0o600)


def masked(key: str) -> str:
    return (key[:6] + "…" + key[-4:]) if len(key) > 12 else ("已填写" if key else "")


# ---------------------------------------------------------------- 调用
def call(api_name: str, key: str | None = None, **params) -> dict:
    key = key if key is not None else get_key()
    if not key:
        raise WereadError("还没有连接微信读书")
    body = {"api_name": api_name, **params, "skill_version": SKILL_VERSION}  # 参数必须平铺在顶层
    try:
        # 国内服务，直连，不走系统代理
        r = httpx.post(GATEWAY, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=25, trust_env=False)
    except httpx.HTTPError as e:
        raise WereadError(f"连不上微信读书：{type(e).__name__}") from None
    if r.status_code in (401, 403):
        raise WereadError("微信读书 API Key 无效或已过期，请重新获取")
    try:
        data = r.json()
    except ValueError:
        raise WereadError(f"微信读书返回了无法识别的内容（HTTP {r.status_code}）") from None
    if not isinstance(data, dict):
        raise WereadError("微信读书返回了无法识别的内容")
    if data.get("errcode") not in (None, 0):
        msg = data.get("errmsg") or data.get("msg") or f"错误码 {data.get('errcode')}"
        if r.status_code in (401, 403) or "key" in str(msg).lower():
            raise WereadError(f"微信读书 API Key 无效或已过期：{msg}")
        raise WereadError(f"微信读书返回错误：{msg}")
    if r.status_code >= 400:
        raise WereadError(f"微信读书返回错误（HTTP {r.status_code}）")
    # 兼容业务字段包在 data 里的回包
    inner = data.get("data")
    if isinstance(inner, dict) and not ({"books", "updated", "reviews", "book"} & data.keys()):
        return inner
    return data


def verify(key: str) -> dict:
    d = call("/user/notebooks", key=key, count=1)
    return {"note_books": d.get("totalBookCount"), "notes": d.get("totalNoteCount")}


# ---------------------------------------------------------------- 状态
_lock = threading.Lock()
_progress: dict = {"running": False}


def _load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def status() -> dict:
    key = get_key()
    with _lock:
        prog = dict(_progress)
    return {"connected": bool(key), "key_masked": masked(key), "key_page": KEY_PAGE,
            "last": _load_state(), "sync": prog}


def _set(**kw):
    with _lock:
        _progress.update(kw)


# ---------------------------------------------------------------- 匹配已有的书
_PUNCT = re.compile(r"[\s·•・:：,，.。!！?？'\"“”‘’()（）\[\]【】《》<>〈〉—\-_/]+")
_AUTHOR_TAG = re.compile(r"[\[\(（【〔][^\]\)）】〕]{1,6}[\]\)）】〕]")


def _norm_title(t: str) -> str:
    return _PUNCT.sub("", (t or "").lower())


def _norm_author(a: str) -> str:
    a = _AUTHOR_TAG.sub("", a or "")  # 去掉 [美]、（英）这类国籍标注
    a = re.split(r"[,，、/;；]| 著| 译", a)[0]
    return _PUNCT.sub("", a.lower())


def _same_author(a: str, b: str) -> bool:
    a, b = _norm_author(a), _norm_author(b)
    return not a or not b or a in b or b in a


# ---------------------------------------------------------------- 同步
def _status_from(progress: int | None, finished: bool, seconds: int | None = None) -> str:
    if finished or (progress or 0) >= 100:
        return "done"
    # 进度显示 0% 但已经读了几分钟的书（比如只看了前言），也算「在读」
    return "reading" if (progress or 0) > 0 or (seconds or 0) >= 300 else "want"


_RANK = {"want": 0, "reading": 1, "done": 2}


def _pos(rng) -> int:
    m = re.match(r"\s*(\d+)", str(rng or ""))
    return int(m.group(1)) if m else 0


def _fetch_notes(wid: str) -> list[dict]:
    """一本书的划线 + 想法/点评。想法如果是针对某条划线写的，就合并成一条。"""
    marks = call("/book/bookmarklist", bookId=wid)
    chapters = {c.get("chapterUid"): c for c in marks.get("chapters") or []}

    def chap(uid, idx=None, name=""):
        c = chapters.get(uid) or {}
        return {"chapter_uid": uid, "chapter_idx": c.get("chapterIdx", idx), "chapter_title": c.get("title") or name or ""}

    by_range = {}
    for m in marks.get("updated") or []:
        if not m.get("markText"):
            continue
        by_range[(m.get("chapterUid"), m.get("range"))] = {
            "note_id": f"m:{m.get('bookmarkId')}", "kind": "mark", "mark_text": m["markText"], "content": "",
            "pos": _pos(m.get("range")), "created_at": m.get("createTime"), **chap(m.get("chapterUid")),
        }

    reviews, synckey = [], 0
    for _ in range(50):  # 最多翻 50 页
        d = call("/review/list/mine", bookid=wid, count=50, synckey=synckey)
        reviews += [x.get("review") or {} for x in d.get("reviews") or []]
        if not d.get("hasMore") or d.get("synckey") in (None, synckey):
            break
        synckey = d["synckey"]

    out = []
    for rv in reviews:
        if not (rv.get("content") or rv.get("abstract")):
            continue
        uid = rv.get("chapterUid")
        by_range.pop((uid, rv.get("range")), None)  # 已经包含在这条想法里的划线
        out.append({
            "note_id": f"r:{rv.get('reviewId')}", "kind": "review", "mark_text": rv.get("abstract") or "",
            "content": rv.get("content") or "", "pos": _pos(rv.get("range")), "created_at": rv.get("createTime"),
            **chap(uid, rv.get("chapterIdx"), rv.get("chapterName") or ("" if uid else "书评")),
        })
    return list(by_range.values()) + out


def _fetch_book(item: dict) -> dict:
    wid = item["bookId"]
    out = {"progress": None, "notes": None, "error": ""}
    try:
        out["progress"] = (call("/book/getprogress", bookId=wid).get("book") or {})
    except WereadError as e:
        out["error"] = str(e)
    nb = item.get("_nb") or {}
    if (nb.get("noteCount") or 0) + (nb.get("reviewCount") or 0) > 0:
        try:
            out["notes"] = _fetch_notes(wid)
        except WereadError as e:
            out["error"] = str(e)
    return out


def _save_book(item: dict, got: dict, index: dict, by_title: dict, ignored: set) -> str:
    wid = item["bookId"]
    if wid in ignored:
        return "skipped"
    prog, nb = got["progress"] or {}, item.get("_nb") or {}
    progress = prog.get("progress", nb.get("readingProgress"))
    finished = bool(item.get("finishReading") or nb.get("markedStatus") == 1 or prog.get("finishTime"))
    info = {
        "progress": progress, "finished": finished,
        # 文档写的是 recordReadingTime，实测一直是 0，真正的累计时长在 readingTime（秒）
        "reading_seconds": max(prog.get("readingTime") or 0, prog.get("recordReadingTime") or 0) or None,
        "last_read": prog.get("updateTime") or item.get("readUpdateTime"),
        "finish_time": prog.get("finishTime"),
        "reader_link": item.get("readerLink") or "", "deep_link": item.get("deepLink") or "",
        "category": item.get("category") or "",
        "mark_count": nb.get("noteCount") or 0, "review_count": nb.get("reviewCount") or 0,
        "on_weread_shelf": not item.get("_notes_only"),
        "synced_at": time.time(),
    }
    status = _status_from(progress, finished, info["reading_seconds"])
    title, author, cover = (item.get("title") or "").strip(), (item.get("author") or "").strip(), item.get("cover") or ""
    if not title:
        return "skipped"

    book = index.get(wid)
    if not book:
        book = next((b for b in by_title.get(_norm_title(title), []) if not b.get("weread_id")
                     and _same_author(b["author"], author)), None)
    if book:
        fields = {"weread_id": wid, "weread_json": json.dumps(info, ensure_ascii=False), "on_shelf": 1}
        if _RANK[status] > _RANK.get(book["status"], 0):  # 只往前推进，不把「读完」改回「在读」
            fields["status"] = status
        if cover and not book.get("cover_url"):
            fields["cover_url"] = cover
        db.update_book(book["id"], **fields)
        book["weread_id"] = wid  # 同一轮里别的条目不要再匹配到这本
        bid, result = book["id"], "updated"
    else:
        meta = {"category": info["category"], "source": "weread"} if info["category"] else {"source": "weread"}
        bid = db.add_book(title, author, meta=meta, cover_url=cover)
        db.update_book(bid, status=status, weread_id=wid, weread_json=json.dumps(info, ensure_ascii=False))
        result = "added"
    if got["notes"] is not None:
        db.replace_weread_notes(bid, got["notes"])
    return result


def _run_sync():
    t0 = time.time()
    try:
        _set(stage="正在读取书架…", done=0, total=0)
        shelf = call("/shelf/sync")
        items = {}
        for b in shelf.get("books") or []:
            wid = str(b.get("bookId") or "")
            if wid and not wid.startswith("MP_"):  # MP_ 开头的是公众号，不是书
                items[wid] = {**b, "bookId": wid}

        _set(stage="正在读取笔记本…")
        last_sort = None
        for _ in range(100):
            d = call("/user/notebooks", count=100, **({"lastSort": last_sort} if last_sort else {}))
            page = d.get("books") or []
            for nb in page:
                wid = str(nb.get("bookId") or "")
                if not wid or wid.startswith("MP_"):
                    continue
                if wid not in items:  # 有笔记但已经不在书架上的书，也导进来
                    items[wid] = {**(nb.get("book") or {}), "bookId": wid, "_notes_only": True}
                items[wid]["_nb"] = nb
            if not d.get("hasMore") or not page:
                break
            last_sort = page[-1].get("sort")

        ignored = db.weread_ignored()
        todo = [it for it in items.values() if it["bookId"] not in ignored]
        _set(stage="正在导入进度和划线…", total=len(todo), done=0)
        index = db.weread_index()
        by_title: dict[str, list] = {}
        for b in db.list_books(shelf_only=False):
            by_title.setdefault(_norm_title(b["title"]), []).append(b)

        counts = {"added": 0, "updated": 0, "skipped": 0}
        errors = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {pool.submit(_fetch_book, it): it for it in todo}
            for i, f in enumerate(as_completed(futs), 1):
                it, got = futs[f], f.result()
                if got["error"]:
                    errors.append(f"《{it.get('title', '')}》：{got['error']}")
                counts[_save_book(it, got, index, by_title, ignored)] += 1  # 数据库只在这个线程里写
                _set(done=i, stage=f"正在导入《{it.get('title', '')}》")
        result = {**counts, "total": len(items), "ignored": len(items) - len(todo),
                  "notes": sum(db.weread_note_counts().values()), "errors": errors[:10],
                  "error_count": len(errors), "seconds": round(time.time() - t0, 1)}
        STATE_PATH.write_text(json.dumps({"last_sync": time.time(), "result": result}, ensure_ascii=False), encoding="utf-8")
        _set(running=False, stage="完成", result=result, error="")
    except WereadError as e:
        _set(running=False, stage="失败", error=str(e))
    except Exception as e:  # 不让后台线程悄悄挂掉
        _set(running=False, stage="失败", error=f"同步出错：{type(e).__name__}: {e}")


def start_sync() -> bool:
    if not get_key():
        raise WereadError("还没有连接微信读书")
    with _lock:
        if _progress.get("running"):
            return False
        _progress.clear()
        _progress.update(running=True, stage="准备同步…", started_at=time.time(), done=0, total=0)
    threading.Thread(target=_run_sync, daemon=True).start()
    return True
