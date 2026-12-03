"""Decode Chinese novel txt files and keep line/character offsets."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_BOMS = (
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)

# Very common characters in simplified and traditional Chinese prose.  They are
# used only to pick the most plausible decoding when several codecs succeed.
_COMMON = set(
    "的一是不了人我在有他这为之大来以个中上们到说国和地也子时道出而要于就下得可你年生自会那后能对着事其里所去行过家十用发天如然作方成者多日都三小军二无同么经法当起与好看学进种将还分此心前面又定见只主没公从"
    "這為個中上們說國和地也子時道出而要於就下得可你年生自會那後能對著事其裡所去行過家十用發天如然作方成者多日都三小軍二無同麼經法當起與好看學進種將還分此心前面又定見只主沒公從"
)
_PUNCT = set("，。！？；：、（）《》“”‘’…—「」『』")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

# Multi-line-capable punctuation that `str.splitlines` treats as a newline.
_LINE_BREAK_RE = re.compile(r"\r\n|\r|\n|\x0b|\x0c|\x1c|\x1d|\x1e|\x85|\u2028|\u2029")


@dataclass(slots=True)
class SourceLine:
    no: int
    text: str
    start: int
    end: int

    @property
    def blank(self) -> bool:
        return not self.text.strip()


@dataclass(slots=True)
class Document:
    path: Path
    text: str
    encoding: str
    lines: list[SourceLine] = field(default_factory=list)
    title: str = ""
    author: str = ""

    def line(self, no: int) -> SourceLine:
        return self.lines[no - 1]

    def slice_lines(self, start_no: int, end_no: int | None = None) -> str:
        """Return text from line ``start_no`` up to (not including) ``end_no``."""
        if not self.lines:
            return ""
        start = max(1, start_no)
        end = len(self.lines) + 1 if end_no is None else min(end_no, len(self.lines) + 1)
        if start >= end:
            return ""
        return self.text[self.lines[start - 1].start : self.lines[end - 1].start]


def _plausibility(text: str) -> float:
    if not text:
        return -1e9
    sample = text[:20000]
    n = len(sample)
    cjk = len(_CJK_RE.findall(sample))
    common = sum(1 for ch in sample if ch in _COMMON)
    punct = sum(1 for ch in sample if ch in _PUNCT)
    controls = sum(1 for ch in sample if ch == "\x00" or (ord(ch) < 32 and ch not in "\r\n\t"))
    return (cjk + common * 2.5 + punct * 0.5) / n - controls / n * 3.0


def decode_bytes(data: bytes) -> tuple[str, str]:
    """Decode *data* and return ``(text, encoding)``.

    Tries BOM-marked encodings first, then utf-8 / gb18030 / big5 / utf-16 and
    keeps the most plausible result.  This stays dependency-free but handles the
    usual UTF-8, GBK/GB18030 and Big5 novel files.
    """
    for bom, encoding in _BOMS:
        if data.startswith(bom):
            try:
                return data.decode(encoding), encoding
            except UnicodeDecodeError:
                break

    candidates: list[tuple[float, int, str, str]] = []
    order = ["utf-8", "gb18030", "big5", "utf-16"]
    for prio, encoding in enumerate(order):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        candidates.append((_plausibility(text), -prio, encoding, text))

    if not candidates:
        return data.decode("utf-8", "replace"), "utf-8(replace)"

    _, _, encoding, text = max(candidates, key=lambda item: (item[0], item[1]))
    text = text.removeprefix("\ufeff")
    return text, encoding


def split_lines(text: str) -> list[SourceLine]:
    lines: list[SourceLine] = []
    pos = 0
    no = 1
    for match in _LINE_BREAK_RE.finditer(text):
        raw = text[pos : match.start()]
        lines.append(SourceLine(no=no, text=raw, start=pos, end=match.end()))
        pos = match.end()
        no += 1
    if pos < len(text):
        lines.append(SourceLine(no=no, text=text[pos:], start=pos, end=len(text)))
    return lines


_TITLE_AUTHOR_RE = re.compile(r"^(?P<title>.+?)\s+作者\s*[:：]\s*(?P<author>.+?)\s*$")
_AUTHOR_RE = re.compile(r"^作者\s*[:：]\s*(?P<author>.+?)\s*$")


def _parse_meta(lines: list[SourceLine]) -> tuple[str, str]:
    title = ""
    author = ""
    for line in lines[:8]:
        text = line.text.strip().lstrip("\ufeff").strip()
        if not text:
            continue
        match = _TITLE_AUTHOR_RE.match(text)
        if match:
            title = match.group("title").strip()
            author = match.group("author").strip()
            return title, author
        match = _AUTHOR_RE.match(text)
        if match and not author:
            author = match.group("author").strip()
            continue
        if not title and not author:
            title = text
    return title, author


def read_document(path: str | Path) -> Document:
    path = Path(path)
    data = path.read_bytes()
    text, encoding = decode_bytes(data)
    lines = split_lines(text)
    title, author = _parse_meta(lines)
    if not title:
        title = path.stem.strip()
    return Document(
        path=path,
        text=text,
        encoding=encoding,
        lines=lines,
        title=title,
        author=author,
    )
