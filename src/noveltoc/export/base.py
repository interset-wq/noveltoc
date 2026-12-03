"""Shared export helpers."""

from __future__ import annotations

from dataclasses import dataclass

from ..model import Book, TocNode


@dataclass(slots=True)
class Section:
    title: str
    node: TocNode
    paragraphs: list[str]


def ensure_tree(book: Book) -> None:
    if book.root is None:
        book.build_tree()


def paragraphs_for(book: Book, node: TocNode) -> list[str]:
    text = book.document.text[node.body_start : node.body_end]
    paragraphs: list[str] = []
    for line in text.splitlines():
        line = line.strip().replace("\u3000", " ").strip()
        if line:
            paragraphs.append(line)
    return paragraphs


def front_matter(book: Book) -> Section | None:
    """Text before the first detected heading (title/author/intro/setup)."""
    ensure_tree(book)
    if book.root is None or not book.root.children:
        return None
    first = book.document.line(book.root.children[0].line_no)
    if first.start <= 0:
        return None
    raw = book.document.text[: first.start]
    paragraphs: list[str] = []
    for line in raw.splitlines():
        text = line.strip().replace("\u3000", " ").strip()
        if not text:
            continue
        if text == book.title or text.startswith("作者"):
            continue
        if text.rstrip("：:") in ("简介", "内容简介", "作品简介", "正文", "目录"):
            continue
        paragraphs.append(text)
    if sum(len(paragraph) for paragraph in paragraphs) < 20:
        return None
    title = "简介" if "简介" in raw else "前言"
    node = TocNode(
        title=title,
        level=2,
        line_no=0,
        body_start=0,
        body_end=first.start,
    )
    return Section(title=title, node=node, paragraphs=paragraphs)


def content_nodes(book: Book) -> list[TocNode]:
    ensure_tree(book)
    nodes: list[TocNode] = []

    def walk(node: TocNode) -> None:
        if node.level >= 2:
            nodes.append(node)
        for child in node.children:
            walk(child)

    for child in book.root.children if book.root else []:
        walk(child)
    return nodes


def sections(book: Book, fallback_title: str | None = None) -> list[Section]:
    nodes = content_nodes(book)
    if nodes:
        return [
            Section(title=node.title, node=node, paragraphs=paragraphs_for(book, node))
            for node in nodes
        ]

    title = fallback_title or book.title or book.document.path.stem
    node = TocNode(
        title=title,
        level=2,
        line_no=1,
        body_start=0,
        body_end=len(book.document.text),
    )
    return [Section(title=title, node=node, paragraphs=paragraphs_for(book, node))]
