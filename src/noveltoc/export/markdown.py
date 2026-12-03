"""Export a parsed book as a single Markdown file."""

from __future__ import annotations

from pathlib import Path

from ..model import Book, TocNode
from .base import ensure_tree, front_matter, paragraphs_for, sections


def _heading(level: int, text: str) -> str:
    return "#" * min(level, 6) + " " + text.strip()


def export_markdown(book: Book, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ensure_tree(book)

    lines: list[str] = [_heading(1, book.title), ""]
    if book.author:
        lines.extend([f"> 作者：{book.author}", ""])

    front = front_matter(book)
    if front is not None:
        lines.extend([_heading(2, front.title), ""])
        for paragraph in front.paragraphs:
            lines.extend([paragraph, ""])

    if book.root is None or not book.root.children:
        lines.extend(_section_lines(book, sections(book)[0].node, 2))
    else:
        for child in book.root.children:
            if child.children:
                lines.extend([_heading(2, child.title), ""])
                for chapter in child.children:
                    lines.extend(_section_lines(book, chapter, 3))
            else:
                lines.extend(_section_lines(book, child, 2))

    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return path


def _section_lines(book: Book, node: TocNode, level: int) -> list[str]:
    lines = [_heading(level, node.title), ""]
    for paragraph in paragraphs_for(book, node):
        lines.extend([paragraph, ""])
    return lines
