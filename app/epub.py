"""EPUB 解析：按阅读顺序抽出章节，保留段落结构（阅读器要用），同时生成给大模型的纯文本。"""
import re
import warnings

import ebooklib
from bs4 import BeautifulSoup, NavigableString, Tag, XMLParsedAsHTMLWarning
from ebooklib import epub

from . import book as bookfmt

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
warnings.filterwarnings("ignore", category=UserWarning, module="ebooklib")
warnings.filterwarnings("ignore", category=FutureWarning, module="ebooklib")

BLOCK = {"p", "div", "section", "article", "blockquote", "li", "ul", "ol", "dl", "dt", "dd", "pre", "table",
         "tr", "td", "th", "figure", "figcaption", "header", "footer", "aside", "nav", "main", "body",
         "h1", "h2", "h3", "h4", "h5", "h6", "hr", "br"}
HEAD = {"h1", "h2", "h3", "h4", "h5", "h6"}
_WS = re.compile(r"[ \t\r\n 　]+")


def _meta(book, name: str) -> str:
    vals = book.get_metadata("DC", name)
    return vals[0][0].strip() if vals and vals[0] and vals[0][0] else ""


def _is_noteref(tag: Tag) -> bool:
    """正文里的脚注编号（<sup>12</sup>、epub:type="noteref"）：阅读时去掉。"""
    if tag.get("epub:type") == "noteref" or "noteref" in (tag.get("role") or ""):
        return True
    return tag.name == "sup" and bool(re.fullmatch(r"[\[\(（〔]?\d{1,3}[\]\)）〕]?", tag.get_text(strip=True)))


def _blocks(root: Tag) -> list[list[str]]:
    out: list[list[str]] = []
    buf: list[str] = []

    def flush(kind="p"):
        text = _WS.sub(" ", "".join(buf)).strip()
        buf.clear()
        if text:
            out.append([kind, text])

    def walk(el: Tag):
        for node in el.children:
            if isinstance(node, NavigableString):
                if node.__class__.__name__ in ("Comment", "Doctype", "ProcessingInstruction", "Declaration"):
                    continue
                buf.append(str(node))
            elif isinstance(node, Tag):
                name = node.name.lower() if node.name else ""
                if name in ("script", "style", "img", "svg", "math", "head", "title"):
                    continue
                if name in HEAD:
                    flush()
                    buf.append(node.get_text(" "))
                    flush("h")
                elif name in BLOCK:
                    flush()
                    walk(node)
                    flush()
                elif _is_noteref(node):
                    continue
                else:  # 行内元素：span、a、b、em ……
                    walk(node)

    walk(root)
    flush()
    return out


def parse_epub(path: str) -> dict:
    book = epub.read_epub(path)
    title = _meta(book, "title")
    author = _meta(book, "creator")

    chapters = []
    for idref, _linear in book.spine:
        item = book.get_item_with_id(idref)
        if not item or item.get_type() != ebooklib.ITEM_DOCUMENT:
            continue
        soup = BeautifulSoup(item.get_content(), "lxml")
        blocks = _blocks(soup.body or soup)
        if sum(len(s) for _, s in blocks) < 30:  # 封面、空白页
            continue
        heading = next((s for t, s in blocks if t == "h"), "")
        chapters.extend(bookfmt.split_by_headings(blocks, heading))

    structured = bookfmt.finalize(chapters)
    text = bookfmt.to_text(structured)
    return {
        "title": title,
        "author": author,
        "chapter_count": len(structured["chapters"]),
        "book": structured,
        "text": text,
        "chars": len(text),
    }
