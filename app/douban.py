"""从豆瓣查书：真实评分、评价人数、封面和书籍页链接（不让模型编这些数字）。"""
import asyncio
import re

import httpx
from bs4 import BeautifulSoup

UA = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Referer": "https://book.douban.com/",
}
_cache: dict[str, dict] = {}


def _norm(s: str) -> str:
    return re.sub(r"[\s，,。.·・:：!！?？\"'“”‘’《》()（）\[\]【】\-—_]", "", s or "").lower()


def _author_match(a: str, b: str) -> bool:
    a, b = _norm(re.sub(r"\[.*?\]|（.*?）|\(.*?\)", "", a)), _norm(b)
    if not a or not b:
        return False
    return a in b or b in a or len(set(a) & set(b)) >= 3


async def _subject(client: httpx.AsyncClient, sid: str) -> dict | None:
    r = await client.get(f"https://book.douban.com/subject/{sid}/")
    html = r.text
    # 被限流或遇到验证页时不硬闯，直接当作"这次没查到"
    if r.status_code != 200 or 'property="v:itemreviewed"' not in html:
        return None
    rating = re.search(r'property="v:average">\s*([\d.]+)\s*<', html)
    votes = re.search(r'property="v:votes">(\d+)<', html)
    cover = re.search(r'property="og:image" content="([^"]+)"', html)
    return {
        "douban_rating": rating.group(1) if rating else "",
        "douban_votes": int(votes.group(1)) if votes else 0,
        "cover_url": cover.group(1) if cover else "",
        "douban_url": f"https://book.douban.com/subject/{sid}/",
    }


async def _lookup(client: httpx.AsyncClient, sem: asyncio.Semaphore, book: dict) -> dict | None:
    """查到返回信息；豆瓣确实没有这本书返回 {}；查询失败（网络、限流）返回 None。"""
    title, author = book.get("title", ""), book.get("author", "")
    key = f"{_norm(title)}|{_norm(author)}"
    if key in _cache:
        return _cache[key]
    async with sem:
        await asyncio.sleep(0.6)  # 放慢节奏，请求太密豆瓣会要求验证
        try:
            r = await client.get("https://book.douban.com/j/subject_suggest", params={"q": title})
            if r.status_code != 200:
                return None
            items = [x for x in r.json() if x.get("type") == "b"]
        except (httpx.HTTPError, ValueError):
            return None
        t = _norm(title)
        # 书名一致（或互相包含）的候选，作者对得上的优先
        cands = [x for x in items if _norm(x.get("title")) == t] or \
                [x for x in items if t and (t in _norm(x.get("title")) or _norm(x.get("title")) in t)]
        by_author = [x for x in cands if _author_match(x.get("author_name", ""), author)]
        cands = (by_author or cands)[:3]
        if not cands:
            _cache[key] = {}
            return {}
        # 同一本书常有多个版本，取评价人数最多的那个
        best = None
        for x in cands:
            try:
                info = await _subject(client, x["id"])
            except httpx.HTTPError:
                info = None
            if info and (best is None or info["douban_votes"] > best["douban_votes"]):
                best = info
        if best is None:
            return None
        _cache[key] = best
        return best


async def enrich(books: list[dict], on_progress=None) -> list[dict]:
    """返回与 books 一一对应的豆瓣信息（含义见 _lookup）。on_progress(已完成数) 每查完一本回调一次。"""
    sem = asyncio.Semaphore(2)
    done = 0

    async def one(client, b):
        nonlocal done
        try:
            return await _lookup(client, sem, b)
        finally:
            done += 1
            if on_progress:
                on_progress(done)

    # 豆瓣在国内，直连即可，不走系统代理
    async with httpx.AsyncClient(trust_env=False, timeout=10, headers=UA, follow_redirects=True) as client:
        tasks = [one(client, b) for b in books]
        try:
            return await asyncio.wait_for(asyncio.gather(*tasks), timeout=60)
        except asyncio.TimeoutError:
            return [None for _ in books]


# ---------------------------------------------------------------- 热门短评
STAR_WORDS = {"allstar50": 5, "allstar40": 4, "allstar30": 3, "allstar20": 2, "allstar10": 1}
_comment_sem = asyncio.Semaphore(1)  # 一次只查一本，避免请求太密被豆瓣拦


class Blocked(Exception):
    """豆瓣要求验证或限流，这次查不了（不去绕过）。"""


def parse_comments(html: str, limit: int) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for li in soup.select("li.comment-item"):
        text = li.select_one("span.short")
        if not text or not text.get_text(strip=True):
            continue
        votes = li.select_one("span.vote-count")
        user = li.select_one(".comment-info > a")
        when = li.select_one(".comment-time")
        stars = 0
        star_el = li.select_one(".user-stars")
        if star_el:
            stars = next((v for k, v in STAR_WORDS.items() if k in star_el.get("class", [])), 0)
        out.append({
            "text": text.get_text(strip=True),
            "votes": int(votes.get_text(strip=True)) if votes and votes.get_text(strip=True).isdigit() else 0,
            "user": user.get_text(strip=True) if user else "",
            "stars": stars,
            "date": (when.get_text(strip=True) if when else "")[:10],
        })
        if len(out) >= limit:
            break
    return out


async def hot_comments(sid: str, limit: int = 8) -> list[dict]:
    """豆瓣按"热门"排序的短评前几条。被拦时抛 Blocked。"""
    async with _comment_sem:
        async with httpx.AsyncClient(trust_env=False, timeout=10, headers=UA) as client:
            r = await client.get(
                f"https://book.douban.com/subject/{sid}/comments/", params={"sort": "score", "status": "P"}
            )
    if r.status_code != 200 or "comment-item" not in r.text and "comment-list" not in r.text:
        raise Blocked()
    return parse_comments(r.text, limit)
