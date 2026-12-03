"""Public embedding API for reader apps and web services.

One call parses a novel txt into a chapter tree with body ranges::

    from noveltoc import parse

    book = parse("某书.txt")
    for vol in book.tree.children:            # 两层目录（自动判定深度）
        print(vol.title, len(vol.children))
    text = book.body(book.chapters[0])        # 章节正文
    book.export_epub("某书.epub")

Everything runs on the standard library; the only cost is CPU.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .detect import DetectOptions, detect
from .export import export_epub, export_html, export_markdown
from .model import Book, Document, TocNode
from .reader import read_document

__all__ = ["BookResult", "Chapter", "parse"]


@dataclass(frozen=True)
class Chapter:
    """One heading in the chapter tree, with its body range in the text."""

    title: str
    level: int
    line_no: int
    body_start: int
    body_end: int


class BookResult:
    """Parsed book: chapter tree + body access + export, ready to use."""

    def __init__(self, book: Book) -> None:
        self._book = book
        self._text = book.document.text

    @property
    def title(self) -> str:
        return self._book.title

    @property
    def author(self) -> str:
        return self._book.author

    @property
    def encoding(self) -> str:
        return self._book.encoding

    @property
    def depth(self) -> int:
        return self._book.depth

    @property
    def tree(self) -> TocNode:
        """Root node of the chapter tree (root.children = level-1 headings)."""
        return self._book.root

    @property
    def chapters(self) -> list[Chapter]:
        """All headings flattened in reading order."""
        return [
            Chapter(node.title, node.level, node.line_no, node.body_start, node.body_end)
            for node in _flatten(self._book.root)
        ]

    def body(self, chapter: Chapter | TocNode | int) -> str:
        """Body text of a chapter.

        Accepts a :class:`Chapter`, a :class:`TocNode` from the chapter tree,
        or a 0-based index into :attr:`chapters`.
        """
        if isinstance(chapter, int):
            chapter = self.chapters[chapter]
        return self._text[chapter.body_start : chapter.body_end]

    def to_dict(self) -> dict:
        return self._book.to_dict()

    def export_epub(self, path: str | Path) -> Path:
        return export_epub(self._book, path)

    def export_html(self, path: str | Path) -> Path:
        return export_html(self._book, path)

    def export_markdown(self, path: str | Path) -> Path:
        return export_markdown(self._book, path)


def _flatten(node: TocNode):
    for child in node.children:
        yield child
        yield from _flatten(child)


def parse(
    source: str | Path | Document,
    *,
    min_confidence: float = 0.60,
    allow_unnumbered: bool = False,
    depth: int | str = "auto",
    wide: bool | None = None,
) -> BookResult:
    """Parse a novel txt into a chapter tree, one call away.

    ``source`` is a txt path (or an already-read ``Document``).  ``wide=True``
    forces recall-first mode for heading-less books; by default it kicks in
    automatically when detection finds almost nothing in a large file.
    """
    document = source if isinstance(source, Document) else read_document(str(source))
    options = DetectOptions(
        min_confidence=min_confidence,
        allow_unnumbered=allow_unnumbered,
        depth=depth,
        wide=bool(wide),
    )
    result = detect(document, options)
    if wide is None:
        # 与 CLI 行为一致：大文件几乎一无所获时自动宽候选
        wide = len(result.headings) < 8 and len(document.lines) >= 2000
        if wide:
            options.wide = True
            result = detect(document, options)
    book = Book(document=document, headings=result.headings)
    book.build_tree()
    return BookResult(book)
