"""原文的结构化版本：章 → 段落。阅读器、原文检索、解读里的「原文」链接都用它，位置统一记成 (章序号, 段序号)。

新导入的 EPUB 在导入时按 HTML 的段落结构解析好，存成 data/epubs/{id}.json；
早先导入的书只存了纯文本（data/epubs/{id}.txt），这里用规则把它还原成章和段。
"""
import json
import re
import threading

from . import db

_HEADING = re.compile(
    r"^(第[一二三四五六七八九十百千零〇两\d]+[章节部篇卷回讲]|"
    r"(前言|序言|序|自序|代序|引言|引子|导言|导论|绪论|楔子|后记|尾声|结语|结论|致谢|鸣谢|附录|注释|尾注|参考文献|推荐序|推荐语|译者序|译后记|中文版序)"
    r"(\s|$|[：:·　])|"
    r"(chapter|part|book)\s+[\dIVXLCivxlc一二三四五六七八九十]+\b|prologue\b|epilogue\b|introduction\b|preface\b)",
    re.I,
)
_ENDS_SENTENCE = re.compile(r"[。！？!?…”」』）)\.：:]$")
_STARTS_CONT = re.compile(r"^[，。、；：！？）」』”,.;:!?)]")
_PART_RE = re.compile(r"^【第(\d+)部分】(.*)$")

_cache: dict[int, tuple[float, dict]] = {}
_lock = threading.Lock()


def json_path(bid: int):
    return db.epub_text_path(bid).with_suffix(".json")


def finalize(chapters: list[dict]) -> dict:
    """补上每章字数和全书字数。chapters: [{title, blocks: [[type, text], ...]}]，type 为 h（小标题）或 p。"""
    total = 0
    out = []
    for ch in chapters:
        blocks = [[t, s] for t, s in ch["blocks"] if s.strip()]
        if not blocks:
            continue
        n = sum(len(s) for _, s in blocks)
        out.append({"title": ch["title"].strip() or blocks[0][1][:24], "blocks": blocks, "chars": n, "start": total})
        total += n
    return {"chapters": out, "chars": total}


def to_text(book: dict) -> str:
    """给大模型读的纯文本（生成解读时用），沿用【第N部分】的格式。"""
    parts = []
    for i, ch in enumerate(book["chapters"], 1):
        parts.append(f"【第{i}部分】{ch['title']}\n" + "\n".join(s for _, s in ch["blocks"]))
    return "\n\n".join(parts)


def split_by_headings(blocks: list[list[str]], title: str, min_chars: int = 300) -> list[dict]:
    """一个文件里装了好几章时，在「第X章」这类标题处切开；挨得很近的一串标题是目录，不切。"""
    cands = [i for i, (t, s) in enumerate(blocks) if len(s) <= 40 and (t == "h" or _HEADING.match(s))]
    cuts = []
    for k, i in enumerate(cands):
        nxt = cands[k + 1] if k + 1 < len(cands) else len(blocks)
        body = sum(len(s) for _, s in blocks[i + 1:nxt])
        if body >= min_chars and _HEADING.match(blocks[i][1]):
            cuts.append(i)
    if not cuts:
        return [{"title": title, "blocks": blocks}]
    out = []
    if cuts[0] > 0:
        out.append({"title": title, "blocks": blocks[:cuts[0]]})
    for k, i in enumerate(cuts):
        end = cuts[k + 1] if k + 1 < len(cuts) else len(blocks)
        head = blocks[i][1]
        body = blocks[i + 1:end]
        # 「第一章」下一行是短标题（「再好好想想」）：合成一个标题
        if body and len(body[0][1]) <= 30 and re.fullmatch(r"第[^\s]{1,6}[章节部篇卷回讲]", head) \
                and not body[0][1].endswith("。"):
            head = f"{head} {body[0][1]}"
            body = body[1:]
        out.append({"title": head, "blocks": [["h", head]] + body})
    return out


def _from_legacy_text(text: str) -> dict:
    parts: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        m = _PART_RE.match(line)
        if m:
            parts.append((m.group(2).strip(), []))
        elif line.strip():
            if not parts:
                parts.append(("", []))
            parts[-1][1].append(line.strip())

    chapters = []
    for title, lines in parts:
        paras: list[str] = []
        glue = False  # 上一行是被拆开的脚注编号，下一行要接回同一段
        for s in lines:
            if re.fullmatch(r"\d{1,4}", s) and paras:
                if len(paras[-1]) > 30:  # 正文里的脚注编号：去掉，句子没完就接着拼
                    glue = not _ENDS_SENTENCE.search(paras[-1])
                    continue
                paras.append(s)  # 紧跟标题的数字是首字下沉（「20」09年夏天）
                glue = True
                continue
            # 首字下沉被拆成单独一行的「对」、句中断开的标点：接回去
            drop_cap = paras and len(paras[-1]) == 1 and re.match(r"[\u4e00-\u9fff]", paras[-1])
            if paras and (glue or drop_cap or _STARTS_CONT.match(s)):
                paras[-1] += s
            else:
                paras.append(s)
            glue = False
        blocks = [["p", p] for p in paras]
        chapters.extend(split_by_headings(blocks, title))
    return finalize(chapters)


def load(bid: int) -> dict | None:
    jp, tp = json_path(bid), db.epub_text_path(bid)
    src = jp if jp.exists() else tp
    if not src.exists():
        return None
    mtime = src.stat().st_mtime
    with _lock:
        hit = _cache.get(bid)
        if hit and hit[0] == mtime:
            return hit[1]
    if src == jp:
        book = json.loads(jp.read_text(encoding="utf-8"))
    else:
        book = _from_legacy_text(tp.read_text(encoding="utf-8"))
    with _lock:
        _cache[bid] = (mtime, book)
    return book


def save(bid: int, book: dict):
    json_path(bid).write_text(json.dumps(book, ensure_ascii=False), encoding="utf-8")
    db.epub_text_path(bid).write_text(to_text(book), encoding="utf-8")
