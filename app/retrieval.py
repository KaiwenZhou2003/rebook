"""在导入的原文里找和问题相关的段落（本地 BM25，不联网、不花 token）。

中文按相邻两字（bigram）切词，英文按单词；选中的文字如果在原文里原样出现，直接加权命中。
"""
import math
import re
import threading
from collections import Counter

from . import book as bookfmt

PASSAGE_CHARS = 600      # 每个片段大约多长
CONTEXT_BUDGET = 9000    # 一次最多给模型多少字原文
TOP_K = 7

_CJK_RUN = re.compile(r"[一-鿿]+")
_WORD = re.compile(r"[A-Za-z][A-Za-z\-']+|\d+(?:\.\d+)?")
_PUNCT = re.compile(r"[\s，。、；：？！“”‘’「」『』（）《》〈〉【】…—·,.;:?!\"'()\[\]<>\-]+")

_cache: dict[int, tuple[dict, "Index"]] = {}
_lock = threading.Lock()


def tokens(text: str) -> list[str]:
    out = []
    for run in _CJK_RUN.findall(text):
        if len(run) == 1:
            out.append(run)
        out.extend(run[i:i + 2] for i in range(len(run) - 1))
    out.extend(w.lower() for w in _WORD.findall(text))
    return out


def _norm(s: str) -> str:
    return _PUNCT.sub("", s)


def _norm_map(s: str) -> tuple[str, list[int]]:
    """去掉标点空白后的字符串，以及每个字符在原文里的位置。"""
    keep = [(i, c) for i, c in enumerate(s) if not _PUNCT.fullmatch(c)]
    return "".join(c for _, c in keep), [i for i, _ in keep]


class Index:
    def __init__(self, book: dict):
        self.passages: list[dict] = []
        for ci, ch in enumerate(book["chapters"]):
            buf, first = [], 0
            for bi, (_, text) in enumerate(ch["blocks"]):
                if not buf:
                    first = bi
                buf.append(text)
                if sum(len(x) for x in buf) >= PASSAGE_CHARS:
                    self.passages.append({"ch": ci, "b": first, "nb": len(buf), "label": ch["title"], "text": "\n".join(buf)})
                    buf = []
            if buf:
                self.passages.append({"ch": ci, "b": first, "nb": len(buf), "label": ch["title"], "text": "\n".join(buf)})
        self.tf = [Counter(tokens(p["text"])) for p in self.passages]
        self.lens = [sum(c.values()) for c in self.tf]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 1
        df = Counter()
        for c in self.tf:
            df.update(c.keys())
        n = len(self.passages)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}
        self.norm = [_norm(p["text"]) for p in self.passages]

    def search(self, query: str, quote: str = "", history: str = "") -> list[int]:
        scores = self.scores(query, quote, history)
        ranked = sorted(range(len(scores)), key=lambda i: -scores[i])
        return [i for i in ranked[:TOP_K] if scores[i] > 0]

    def scores(self, query: str, quote: str = "", history: str = "") -> list[float]:
        weights = Counter()
        for t in tokens(query):
            weights[t] += 1.0
        for t in tokens(quote):
            weights[t] += 1.0
        for t in tokens(history):
            weights[t] += 0.3
        k1, b = 1.2, 0.75
        scores = []
        for i, tf in enumerate(self.tf):
            s = 0.0
            for t, w in weights.items():
                f = tf.get(t)
                if f:
                    s += w * self.idf.get(t, 0) * f * (k1 + 1) / (f + k1 * (1 - b + b * self.lens[i] / self.avg))
            scores.append(s)
        # 选中的文字在原文里原样出现（解读里引用的原话常常如此）：直接置顶
        q = _norm(quote)
        if len(q) >= 8:
            probes = [q[i:i + 12] for i in range(0, max(1, len(q) - 11), 6)][:12]
            for i, nt in enumerate(self.norm):
                hits = sum(1 for p in probes if p in nt)
                if hits:
                    scores[i] += 50 * hits
        return scores


def _index(bid: int) -> Index | None:
    b = bookfmt.load(bid)
    if not b:
        return None
    with _lock:
        hit = _cache.get(bid)
        if hit and hit[0] is b:
            return hit[1]
    idx = Index(b)
    with _lock:
        _cache[bid] = (b, idx)
    return idx


def find_passages(bid: int, query: str, quote: str = "", history: str = "") -> list[dict]:
    """返回按原文顺序排好的片段 [{n, label, text}]，相邻片段合并，总长不超过 CONTEXT_BUDGET。"""
    idx = _index(bid)
    if not idx or not idx.passages:
        return []
    top = idx.search(query, quote, history)
    picked: list[int] = []
    used = 0
    for rank, i in enumerate(top):
        # 前两名顺带带上下一段：作者的解释经常接着往下写
        for j in ([i, i + 1] if rank < 2 else [i]):
            if j < len(idx.passages) and j not in picked:
                n = len(idx.passages[j]["text"])
                if used + n > CONTEXT_BUDGET:
                    continue
                picked.append(j)
                used += n
    picked.sort()
    groups: list[list[int]] = []
    for j in picked:
        if groups and j == groups[-1][-1] + 1 and idx.passages[j]["ch"] == idx.passages[groups[-1][-1]]["ch"]:
            groups[-1].append(j)
        else:
            groups.append([j])
    out = []
    for n, g in enumerate(groups, 1):
        first = idx.passages[g[0]]
        last = idx.passages[g[-1]]
        out.append({
            "n": n,
            "label": first["label"],
            "ch": first["ch"], "b": first["b"], "nb": last["b"] + last["nb"] - first["b"],
            "text": "\n".join(idx.passages[j]["text"] for j in g),
        })
    return out


def locate(bid: int, text: str, verbatim: bool = False) -> dict | None:
    """给解读里的一段话找原文位置：{ch, b, nb, exact}。verbatim=True 表示这段话应该是原文引语，优先找原样出现的地方。"""
    idx = _index(bid)
    if not idx or not idx.passages or not text.strip():
        return None
    book = bookfmt.load(bid)
    q = _norm(re.sub(r"[（(]大意[)）]", "", text))
    if verbatim and len(q) >= 6:
        probe = q[: min(len(q), 16)]
        for ci, ch in enumerate(book["chapters"]):
            for bi, (_, s) in enumerate(ch["blocks"]):
                ns, pos_map = _norm_map(s)
                pos = ns.find(probe)
                if pos < 0:
                    continue
                full = ns.find(q, pos)
                end = (full if full >= 0 else pos) + len(q)
                o = pos_map[pos]
                e = pos_map[min(end, len(ns)) - 1] + 1
                return {"ch": ci, "b": bi, "nb": 1, "exact": True, "o": o, "len": e - o}
    scores = idx.scores(text, quote=text if verbatim else "")
    best = max(range(len(scores)), key=lambda i: scores[i])
    if scores[best] <= 0:
        return None
    p = idx.passages[best]
    return {"ch": p["ch"], "b": p["b"], "nb": p["nb"], "exact": False}


def locate_chapter(bid: int, title: str) -> dict | None:
    """解读「结构脉络」里的章节标题 → 原文里那一章的开头。"""
    book = bookfmt.load(bid)
    if not book:
        return None
    t = _norm(title)
    head = re.match(r"第[^\s]{1,6}?[章节部篇卷回讲]", title.strip())
    for ci, ch in enumerate(book["chapters"]):
        ct = _norm(ch["title"])
        if ct and (ct == t or (len(ct) >= 2 and (ct in t or t in ct))):
            return {"ch": ci, "b": 0, "nb": 1, "exact": True}
    if head:
        for ci, ch in enumerate(book["chapters"]):
            if ch["title"].startswith(head.group(0)):
                return {"ch": ci, "b": 0, "nb": 1, "exact": True}
    return None
