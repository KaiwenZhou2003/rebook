"""SQLite 存储：书架、搜索历史。"""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .paths import DATA_DIR

(DATA_DIR / "epubs").mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "readbook.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    original_title TEXT DEFAULT '',
    author TEXT DEFAULT '',
    year TEXT DEFAULT '',
    meta_json TEXT DEFAULT '{}',
    cover_url TEXT DEFAULT '',
    status TEXT DEFAULT 'want',            -- want / reading / done
    has_epub INTEGER DEFAULT 0,
    epub_chars INTEGER DEFAULT 0,
    digest_status TEXT DEFAULT 'none',     -- none / generating / ready / error
    digest_source TEXT DEFAULT '',         -- epub / knowledge
    digest_json TEXT DEFAULT '',
    digest_error TEXT DEFAULT '',
    note TEXT DEFAULT '',
    added_at REAL,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS weread_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    note_id TEXT NOT NULL,                -- 微信读书的 bookmarkId / reviewId
    kind TEXT NOT NULL,                   -- mark 划线 / review 想法或点评
    chapter_uid INTEGER,
    chapter_idx INTEGER,
    chapter_title TEXT DEFAULT '',
    mark_text TEXT DEFAULT '',            -- 划线原文（想法对应的原文）
    content TEXT DEFAULT '',              -- 想法内容
    pos INTEGER DEFAULT 0,                -- 在章节里的位置，用来排序
    created_at REAL,
    UNIQUE(book_id, note_id)
);
CREATE INDEX IF NOT EXISTS idx_weread_notes_book ON weread_notes(book_id);
CREATE TABLE IF NOT EXISTS weread_ignored (
    weread_id TEXT PRIMARY KEY            -- 用户从书架移除过的微信读书书籍，同步时不再导入
);
CREATE TABLE IF NOT EXISTS domain_lists (
    domain TEXT PRIMARY KEY,
    status TEXT DEFAULT 'none',            -- none / generating / ready / error
    result_json TEXT DEFAULT '',
    error TEXT DEFAULT '',
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS usage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL,
    task TEXT,                 -- recommend / domain / digest
    label TEXT DEFAULT '',
    ref TEXT DEFAULT '',
    model TEXT DEFAULT '',
    provider TEXT DEFAULT '',
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,  -- 含思考
    reasoning_tokens INTEGER DEFAULT 0,
    total_tokens INTEGER DEFAULT 0,
    estimated INTEGER DEFAULT 0,          -- 1 = 调用中断、平台没返回用量，按文字长度估算
    ok INTEGER DEFAULT 1,
    seconds REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS book_chat (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    role TEXT NOT NULL,                   -- user / assistant
    content TEXT NOT NULL,
    quote TEXT DEFAULT '',                -- 用户选中的解读文字
    sources_json TEXT DEFAULT '[]',       -- 这次回答参考的原文片段
    ts REAL
);
CREATE INDEX IF NOT EXISTS book_chat_book ON book_chat(book_id, id);
CREATE TABLE IF NOT EXISTS reading (
    book_id INTEGER PRIMARY KEY,
    ch INTEGER DEFAULT 0,                 -- 读到第几章（从 0 起）
    b INTEGER DEFAULT 0,                  -- 这一章的第几段
    pct REAL DEFAULT 0,                   -- 全书进度 0~1
    max_pct REAL DEFAULT 0,               -- 读到过的最远位置
    seconds INTEGER DEFAULT 0,            -- 累计阅读时长
    started_at REAL,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS reading_log (
    book_id INTEGER,
    day TEXT,                             -- 本地日期 YYYY-MM-DD
    seconds INTEGER DEFAULT 0,
    PRIMARY KEY (book_id, day)
);
CREATE TABLE IF NOT EXISTS searches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at REAL
);
"""


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    with conn() as c:
        c.executescript(SCHEMA)
        cols = {r[1] for r in c.execute("PRAGMA table_info(books)")}
        if "on_shelf" not in cols:
            # 0 = 只是点进去看过概览，还没加入书架
            c.execute("ALTER TABLE books ADD COLUMN on_shelf INTEGER DEFAULT 1")
        if "weread_id" not in cols:
            c.execute("ALTER TABLE books ADD COLUMN weread_id TEXT DEFAULT ''")
            c.execute("ALTER TABLE books ADD COLUMN weread_json TEXT DEFAULT ''")
        if "provider" not in {r[1] for r in c.execute("PRAGMA table_info(usage_log)")}:
            c.execute("ALTER TABLE usage_log ADD COLUMN provider TEXT DEFAULT ''")
            c.execute("UPDATE usage_log SET provider='zhipu' WHERE model LIKE 'glm%'")
        # 进程重启后，之前"生成中"的任务已经丢失，标成失败方便重试
        c.execute(
            "UPDATE books SET digest_status='error', digest_error='服务重启，生成中断，请重试' "
            "WHERE digest_status='generating'"
        )
        c.execute(
            "UPDATE domain_lists SET status=CASE WHEN result_json='' THEN 'error' ELSE 'ready' END, "
            "error=CASE WHEN result_json='' THEN '服务重启，生成中断，请重试' ELSE '' END WHERE status='generating'"
        )


def row_to_book(r: sqlite3.Row, with_digest: bool = False) -> dict:
    b = dict(r)
    b["meta"] = json.loads(b.pop("meta_json") or "{}")
    b["weread"] = json.loads(b.pop("weread_json", "") or "null")
    digest = b.pop("digest_json")
    if with_digest:
        b["digest"] = json.loads(digest) if digest else None
    return b


def list_books(shelf_only: bool = True) -> list[dict]:
    sql = "SELECT * FROM books" + (" WHERE on_shelf=1" if shelf_only else "") + " ORDER BY updated_at DESC"
    with conn() as c:
        rows = c.execute(sql).fetchall()
    return [row_to_book(r) for r in rows]


def get_book(book_id: int, with_digest: bool = True) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
    return row_to_book(r, with_digest) if r else None


def find_book(title: str, author: str) -> dict | None:
    with conn() as c:
        r = c.execute(
            "SELECT * FROM books WHERE title=? AND author=?", (title, author)
        ).fetchone()
    return row_to_book(r) if r else None


def add_book(title, author="", original_title="", year="", meta=None, cover_url="", on_shelf=True) -> int:
    now = time.time()
    with conn() as c:
        cur = c.execute(
            "INSERT INTO books (title, author, original_title, year, meta_json, cover_url, on_shelf, added_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (title, author, original_title, year, json.dumps(meta or {}, ensure_ascii=False), cover_url,
             int(on_shelf), now, now),
        )
        return cur.lastrowid


ALLOWED_FIELDS = {
    "status", "note", "has_epub", "epub_chars", "digest_status", "digest_source",
    "digest_json", "digest_error", "cover_url", "title", "author", "on_shelf",
    "weread_id", "weread_json",
}


def update_book(book_id: int, **fields):
    fields = {k: v for k, v in fields.items() if k in ALLOWED_FIELDS}
    if not fields:
        return
    fields["updated_at"] = time.time()
    cols = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        c.execute(f"UPDATE books SET {cols} WHERE id=?", (*fields.values(), book_id))


def delete_book(book_id: int):
    with conn() as c:
        r = c.execute("SELECT weread_id FROM books WHERE id=?", (book_id,)).fetchone()
        if r and r["weread_id"]:  # 下次同步微信读书时不要再把它导回来
            c.execute("INSERT OR IGNORE INTO weread_ignored (weread_id) VALUES (?)", (r["weread_id"],))
        c.execute("DELETE FROM weread_notes WHERE book_id=?", (book_id,))
        c.execute("DELETE FROM books WHERE id=?", (book_id,))
        c.execute("DELETE FROM book_chat WHERE book_id=?", (book_id,))
        c.execute("DELETE FROM reading WHERE book_id=?", (book_id,))
        c.execute("DELETE FROM reading_log WHERE book_id=?", (book_id,))
    for ext in ("txt", "json"):
        (DATA_DIR / "epubs" / f"{book_id}.{ext}").unlink(missing_ok=True)


def save_search(query: str, result: dict) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO searches (query, result_json, created_at) VALUES (?,?,?)",
            (query, json.dumps(result, ensure_ascii=False), time.time()),
        )
        return cur.lastrowid


def list_searches(limit: int = 20) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT id, query, created_at FROM searches ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def get_search(search_id: int) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM searches WHERE id=?", (search_id,)).fetchone()
    if not r:
        return None
    return {"id": r["id"], "query": r["query"], "result": json.loads(r["result_json"])}


def epub_text_path(book_id: int) -> Path:
    return DATA_DIR / "epubs" / f"{book_id}.txt"


# ---------------------------------------------------------------- 领域书单
def get_domain_list(domain: str) -> dict:
    with conn() as c:
        r = c.execute("SELECT * FROM domain_lists WHERE domain=?", (domain,)).fetchone()
    if not r:
        return {"domain": domain, "status": "none", "result": None, "error": "", "updated_at": None}
    return {
        "domain": domain, "status": r["status"], "error": r["error"], "updated_at": r["updated_at"],
        "result": json.loads(r["result_json"]) if r["result_json"] else None,
    }


def set_domain_list(domain: str, status: str, result: dict | None = None, error: str = ""):
    """result 为 None 时保留原有书单（例如"再推荐几本"期间，旧书单照常显示）。"""
    with conn() as c:
        c.execute(
            "INSERT INTO domain_lists (domain, status, result_json, error, updated_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(domain) DO UPDATE SET status=excluded.status, error=excluded.error, "
            "updated_at=excluded.updated_at"
            + (", result_json=excluded.result_json" if result is not None else ""),
            (domain, status, json.dumps(result, ensure_ascii=False) if result is not None else "", error, time.time()),
        )


# ---------------------------------------------------------------- Token 用量
def add_usage(**u):
    cols = ["ts", "task", "label", "ref", "model", "provider", "prompt_tokens", "completion_tokens",
            "reasoning_tokens", "total_tokens", "estimated", "ok", "seconds"]
    u.setdefault("ts", time.time())
    with conn() as c:
        c.execute(
            f"INSERT INTO usage_log ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
            [u.get(k, 0 if k not in ("task", "label", "ref", "model", "provider") else "") for k in cols],
        )


def usage_summary(recent: int = 30) -> dict:
    day_start = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    with conn() as c:
        def agg(where="", args=()):
            r = c.execute(
                "SELECT COUNT(*) n, COALESCE(SUM(total_tokens),0) t, COALESCE(SUM(prompt_tokens),0) p, "
                f"COALESCE(SUM(completion_tokens),0) o, COALESCE(SUM(reasoning_tokens),0) r FROM usage_log {where}", args
            ).fetchone()
            return {"calls": r["n"], "total": r["t"], "prompt": r["p"], "completion": r["o"], "reasoning": r["r"]}
        rows = c.execute("SELECT * FROM usage_log ORDER BY id DESC LIMIT ?", (recent,)).fetchall()
        return {"today": agg("WHERE ts >= ?", (day_start,)), "all": agg(), "recent": [dict(r) for r in rows]}


# ---------------------------------------------------------------- 和书对话
def add_chat(book_id: int, role: str, content: str, quote: str = "", sources=None) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO book_chat (book_id, role, content, quote, sources_json, ts) VALUES (?,?,?,?,?,?)",
            (book_id, role, content, quote, json.dumps(sources or [], ensure_ascii=False), time.time()),
        )
        return cur.lastrowid


def list_chat(book_id: int) -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT * FROM book_chat WHERE book_id=? ORDER BY id", (book_id,)).fetchall()
    out = []
    for r in rows:
        m = dict(r)
        m["sources"] = json.loads(m.pop("sources_json") or "[]")
        out.append(m)
    return out


def clear_chat(book_id: int):
    with conn() as c:
        c.execute("DELETE FROM book_chat WHERE book_id=?", (book_id,))


# ---------------------------------------------------------------- 阅读进度
def get_reading(book_id: int) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM reading WHERE book_id=?", (book_id,)).fetchone()
        if not r:
            return None
        out = dict(r)
        out["days"] = c.execute("SELECT COUNT(*) FROM reading_log WHERE book_id=? AND seconds>=60", (book_id,)).fetchone()[0]
    return out


def all_reading() -> dict[int, dict]:
    with conn() as c:
        return {r["book_id"]: dict(r) for r in c.execute("SELECT * FROM reading")}


def add_reading_time(book_id: int, seconds: int):
    seconds = max(0, min(int(seconds), 600))
    if not seconds:
        return
    now = time.time()
    with conn() as c:
        if not c.execute("SELECT 1 FROM reading WHERE book_id=?", (book_id,)).fetchone():
            c.execute("INSERT INTO reading (book_id, started_at, updated_at) VALUES (?,?,?)", (book_id, now, now))
        c.execute("UPDATE reading SET seconds=seconds+?, updated_at=? WHERE book_id=?", (seconds, now, book_id))
        c.execute(
            "INSERT INTO reading_log (book_id, day, seconds) VALUES (?,?,?) "
            "ON CONFLICT(book_id, day) DO UPDATE SET seconds=reading_log.seconds+excluded.seconds",
            (book_id, time.strftime("%Y-%m-%d"), seconds),
        )


def save_reading(book_id: int, ch: int, b: int, pct: float, seconds: int):
    now = time.time()
    pct = max(0.0, min(1.0, pct))
    seconds = max(0, min(int(seconds), 600))  # 两次上报之间最多记 10 分钟，防止挂机
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    with conn() as c:
        c.execute(
            "INSERT INTO reading (book_id, ch, b, pct, max_pct, seconds, started_at, updated_at) VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(book_id) DO UPDATE SET ch=excluded.ch, b=excluded.b, pct=excluded.pct, "
            "max_pct=MAX(reading.max_pct, excluded.pct), seconds=reading.seconds+excluded.seconds, updated_at=excluded.updated_at",
            (book_id, ch, b, pct, pct, seconds, now, now),
        )
        if seconds:
            c.execute(
                "INSERT INTO reading_log (book_id, day, seconds) VALUES (?,?,?) "
                "ON CONFLICT(book_id, day) DO UPDATE SET seconds=reading_log.seconds+excluded.seconds",
                (book_id, day, seconds),
            )


# ---------------------------------------------------------------- 微信读书
def weread_index() -> dict[str, dict]:
    """已关联微信读书的书：weread_id → 书。"""
    with conn() as c:
        rows = c.execute("SELECT * FROM books WHERE weread_id != ''").fetchall()
    return {r["weread_id"]: row_to_book(r) for r in rows}


def weread_ignored() -> set[str]:
    with conn() as c:
        return {r[0] for r in c.execute("SELECT weread_id FROM weread_ignored")}


def replace_weread_notes(book_id: int, notes: list[dict]):
    with conn() as c:
        c.execute("DELETE FROM weread_notes WHERE book_id=?", (book_id,))
        c.executemany(
            "INSERT OR REPLACE INTO weread_notes (book_id, note_id, kind, chapter_uid, chapter_idx, chapter_title, "
            "mark_text, content, pos, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(book_id, n["note_id"], n["kind"], n.get("chapter_uid"), n.get("chapter_idx"), n.get("chapter_title", ""),
              n.get("mark_text", ""), n.get("content", ""), n.get("pos", 0), n.get("created_at")) for n in notes],
        )


def list_weread_notes(book_id: int) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT * FROM weread_notes WHERE book_id=? ORDER BY COALESCE(chapter_idx, 1e9), pos, created_at",
            (book_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def weread_note_counts() -> dict[int, int]:
    with conn() as c:
        return {r[0]: r[1] for r in c.execute("SELECT book_id, COUNT(*) FROM weread_notes GROUP BY book_id")}
