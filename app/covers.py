"""从 Open Library 找封面（找不到就由前端画文字封面）。"""
import asyncio

import httpx

UA = {"User-Agent": "readbook-personal/0.1"}


async def _one(client: httpx.AsyncClient, book: dict) -> str:
    isbn = (book.get("isbn") or "").replace("-", "").strip()
    try:
        if isbn:
            url = f"https://covers.openlibrary.org/b/isbn/{isbn}-M.jpg?default=false"
            r = await client.head(url, follow_redirects=True)
            if r.status_code == 200:
                return url
        title = book.get("original_title") or book.get("title")
        if not title:
            return ""
        r = await client.get(
            "https://openlibrary.org/search.json",
            params={"title": title, "limit": 1, "fields": "cover_i"},
        )
        docs = r.json().get("docs") or []
        if docs and docs[0].get("cover_i"):
            return f"https://covers.openlibrary.org/b/id/{docs[0]['cover_i']}-M.jpg"
    except (httpx.HTTPError, ValueError):
        pass
    return ""


async def find_covers(books: list[dict]) -> list[str]:
    async with httpx.AsyncClient(timeout=6, headers=UA) as client:
        tasks = [_one(client, b) for b in books]
        try:
            return await asyncio.wait_for(asyncio.gather(*tasks), timeout=12)
        except asyncio.TimeoutError:
            return [""] * len(books)
