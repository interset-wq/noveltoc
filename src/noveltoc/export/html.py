"""Export a parsed book as a self-contained HTML file."""

from __future__ import annotations

import html
from pathlib import Path

from ..model import Book, TocNode
from .base import ensure_tree, front_matter, paragraphs_for, sections

_CSS = """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", serif;
  line-height: 1.85;
  color: #222;
  background: #faf8f4;
}
header { padding: 2rem 1rem 1rem; text-align: center; border-bottom: 1px solid #ddd; }
header h1 { margin: 0 0 .4rem; font-size: 1.7rem; }
header p { margin: 0; color: #777; }
#toc { max-width: 46rem; margin: 0 auto; padding: 1rem 1.2rem; }
#toc ul { padding-left: 1.2rem; }
#toc a { color: #6b4f2a; text-decoration: none; }
#toc a:hover { text-decoration: underline; }
main { max-width: 46rem; margin: 0 auto; padding: 0 1.2rem 4rem; }
section.chapter { margin: 2.4rem 0; }
section.chapter h2, section.chapter h3 { margin: 0 0 .8rem; line-height: 1.4; }
section.chapter h2 { font-size: 1.45rem; }
section.chapter h3 { font-size: 1.2rem; }
section.volume { margin: 2.8rem 0 1rem; padding-top: 1rem; border-top: 1px solid #e2dccf; }
section.volume h2 { font-size: 1.35rem; color: #6b4f2a; }
p { margin: 0 0 .85rem; text-indent: 2em; }
nav#toc details { margin: .2rem 0; }
@media (prefers-color-scheme: dark) {
  body { background: #171614; color: #ddd; }
  header { border-color: #333; }
  header p, #toc a { color: #c9a76a; }
  section.volume { border-color: #333; }
  section.volume h2 { color: #c9a76a; }
}
"""


def export_html(book: Book, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ensure_tree(book)

    front = front_matter(book)
    nav = _nav(book, front)
    body = _body(book, front)
    title = html.escape(book.title or book.document.path.stem)
    author = f"<p>{html.escape(book.author)}</p>" if book.author else ""
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>{_CSS}</style>
</head>
<body>
<header><h1>{title}</h1>{author}</header>
<nav id="toc"><h2>目录</h2>{nav}</nav>
<main>{body}</main>
</body>
</html>
"""
    path.write_text(document, encoding="utf-8")
    return path


def _nav(book: Book, front=None) -> str:
    items = ""
    if front is not None:
        items += f'<li><a href="#ch0">{html.escape(front.title)}</a></li>'
    if book.root is None or not book.root.children:
        return f"<ul>{items}<li>正文</li></ul>"

    def render(node: TocNode) -> str:
        label = html.escape(node.title)
        if node.level == 1 and node.children:
            children = "".join(render(child) for child in node.children)
            return f"<li><span>{label}</span><ul>{children}</ul></li>"
        return f'<li><a href="#ch{node.line_no}">{label}</a></li>'

    return f"<ul>{items}{''.join(render(child) for child in book.root.children)}</ul>"


def _body(book: Book, front=None) -> str:
    if book.root is None or not book.root.children:
        section = sections(book)[0]
        return _render_section(book, section.node, 2)

    parts: list[str] = []
    if front is not None:
        parts.append(_render_front(front))

    def render(node: TocNode, heading: int) -> None:
        if node.level == 1 and node.children:
            paragraphs = paragraphs_for(book, node)
            parts.append(f'<section class="volume" id="ch{node.line_no}">')
            parts.append(f"<h2>{html.escape(node.title)}</h2>")
            for paragraph in paragraphs:
                parts.append(f"<p>{html.escape(paragraph)}</p>")
            parts.append("</section>")
            for child in node.children:
                render(child, 3)
        else:
            parts.append(_render_section(book, node, heading))

    for child in book.root.children:
        render(child, 2)
    return "\n".join(parts)


def _render_front(front) -> str:
    parts = ['<section class="chapter" id="ch0">', f"<h2>{html.escape(front.title)}</h2>"]
    for paragraph in front.paragraphs:
        parts.append(f"<p>{html.escape(paragraph)}</p>")
    parts.append("</section>")
    return "\n".join(parts)


def _render_section(book: Book, node: TocNode, heading: int) -> str:
    parts = [f'<section class="chapter" id="ch{node.line_no}">']
    parts.append(f"<h{heading}>{html.escape(node.title)}</h{heading}>")
    for paragraph in paragraphs_for(book, node):
        parts.append(f"<p>{html.escape(paragraph)}</p>")
    parts.append("</section>")
    return "\n".join(parts)
