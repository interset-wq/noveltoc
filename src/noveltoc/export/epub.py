"""Minimal EPUB 3 writer (no ebooklib dependency)."""

from __future__ import annotations

import html
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from ..model import Book, TocNode
from .base import ensure_tree, front_matter, paragraphs_for, sections

_CSS = """
html { font-size: 100%; }
body {
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", serif;
  line-height: 1.8;
  margin: 0 5%;
  text-align: justify;
}
h1, h2, h3 { line-height: 1.4; text-align: left; }
h1 { font-size: 1.5em; margin: 1.4em 0 0.8em; }
h2 { font-size: 1.25em; margin: 1.2em 0 0.7em; }
p { margin: 0 0 0.75em; text-indent: 2em; }
.title-page { text-align: center; margin-top: 30%; }
.title-page h1 { text-align: center; font-size: 2em; }
.title-page .author { text-indent: 0; color: #555; }
.cover-page { text-align: center; margin: 0; }
.cover-page img { max-width: 100%; max-height: 100vh; }
nav ol { list-style: none; padding-left: 1.1em; }
nav a { text-decoration: none; }
"""


def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def _xhtml(title: str, body: str) -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh-CN" lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>{_esc(title)}</title>
<link rel="stylesheet" type="text/css" href="../style.css"/>
</head>
<body>
{body}
</body>
</html>
"""


def _chapter_id(index: int) -> str:
    return f"ch{index + 1:04d}"


_COVER_MEDIA = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


def export_epub(book: Book, path: str | Path, cover: str | Path | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ensure_tree(book)

    cover_file: str | None = None
    cover_media: str | None = None
    cover_bytes: bytes | None = None
    if cover is not None:
        cover_path = Path(cover)
        cover_media = _COVER_MEDIA.get(cover_path.suffix.lower())
        if cover_media:
            cover_file = f"images/cover{cover_path.suffix.lower()}"
            cover_bytes = cover_path.read_bytes()

    book_title = book.title or book.document.path.stem
    identifier = "urn:uuid:" + str(
        uuid.uuid5(uuid.NAMESPACE_URL, f"{book_title}:{book.author}:{len(book.document.text)}")
    )
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    front = front_matter(book)
    sections_list = sections(book)
    file_by_line: dict[int, str] = {}
    chapter_files: list[tuple[str, str, str]] = []  # (filename, title, xhtml)
    for index, section in enumerate(sections_list):
        filename = f"{_chapter_id(index)}.xhtml"
        file_by_line[section.node.line_no] = filename
        chapter_files.append((filename, section.title, _chapter_xhtml(book, section.node, section.title)))

    nav = _nav_xhtml(book, file_by_line, sections_list, front)
    ncx = _ncx(book, file_by_line, sections_list, identifier, front)
    opf = _opf(
        book,
        book_title,
        identifier,
        modified,
        [item[0] for item in chapter_files],
        has_front=front is not None,
        cover_file=cover_file,
        cover_media=cover_media,
    )
    title_page = _xhtml(
        book_title,
        f'<div class="title-page"><h1>{_esc(book_title)}</h1>'
        + (f'<p class="author">{_esc(book.author)}</p>' if book.author else "")
        + "</div>",
    )

    with zipfile.ZipFile(path, "w") as archive:
        info = zipfile.ZipInfo("mimetype")
        info.compress_type = zipfile.ZIP_STORED
        archive.writestr(info, "application/epub+zip")
        archive.writestr("META-INF/container.xml", _container_xml(), zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/style.css", _CSS, zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/nav.xhtml", nav, zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/toc.ncx", ncx, zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/text/title.xhtml", title_page, zipfile.ZIP_DEFLATED)
        if front is not None:
            archive.writestr("OEBPS/text/front.xhtml", _front_xhtml(front), zipfile.ZIP_DEFLATED)
        if cover_file and cover_bytes is not None:
            archive.writestr(f"OEBPS/{cover_file}", cover_bytes, zipfile.ZIP_DEFLATED)
            cover_page = _xhtml(
                "封面", f'<div class="cover-page"><img src="../{cover_file}" alt="cover"/></div>'
            )
            archive.writestr("OEBPS/text/cover.xhtml", cover_page, zipfile.ZIP_DEFLATED)
        for filename, _title, xhtml in chapter_files:
            archive.writestr(f"OEBPS/text/{filename}", xhtml, zipfile.ZIP_DEFLATED)

    return path


def _front_xhtml(front) -> str:
    parts = [f"<h1>{_esc(front.title)}</h1>"]
    for paragraph in front.paragraphs:
        parts.append(f"<p>{_esc(paragraph)}</p>")
    return _xhtml(front.title, "\n".join(parts))


def _chapter_xhtml(book: Book, node: TocNode, title: str) -> str:
    parts = [f"<h1>{_esc(title)}</h1>"]
    for paragraph in paragraphs_for(book, node):
        parts.append(f"<p>{_esc(paragraph)}</p>")
    return _xhtml(title, "\n".join(parts))


def _container_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


def _nav_xhtml(book: Book, file_by_line: dict[int, str], sections_list, front=None) -> str:
    items = ""
    if front is not None:
        items += f'<li><a href="text/front.xhtml">{_esc(front.title)}</a></li>'
    if book.root is None or not book.root.children:
        href = file_by_line.get(sections_list[0].node.line_no, "ch0001.xhtml")
        items += f'<li><a href="text/{href}">{_esc(sections_list[0].title)}</a></li>'
    else:
        items += "".join(_nav_item(child, file_by_line) for child in book.root.children)
    body = f'<nav epub:type="toc" id="toc"><h1>目录</h1><ol>{items}</ol></nav>'
    return _xhtml("目录", body)


def _nav_item(node: TocNode, file_by_line: dict[int, str]) -> str:
    label = _esc(node.title)
    if node.level == 1 and node.children:
        children = "".join(_nav_item(child, file_by_line) for child in node.children)
        return f"<li><span>{label}</span><ol>{children}</ol></li>"
    href = file_by_line.get(node.line_no)
    if not href:
        return f"<li><span>{label}</span></li>"
    return f'<li><a href="text/{href}">{label}</a></li>'


def _ncx(book: Book, file_by_line: dict[int, str], sections_list, identifier: str, front=None) -> str:
    counter = {"value": 0}

    def first_file(node: TocNode) -> str:
        href = file_by_line.get(node.line_no)
        if href:
            return href
        for child in node.children:
            href = first_file(child)
            if href:
                return href
        return file_by_line.get(sections_list[0].node.line_no, "ch0001.xhtml")

    def point(node: TocNode) -> str:
        counter["value"] += 1
        order = counter["value"]
        inner = ""
        if node.level == 1 and node.children:
            inner = "".join(point(child) for child in node.children)
        href = "front.xhtml" if node.line_no == 0 else first_file(node)
        return (
            f'<navPoint id="np{order}" playOrder="{order}">'
            f"<navLabel><text>{_esc(node.title)}</text></navLabel>"
            f'<content src="text/{href}"/>{inner}</navPoint>'
        )

    points = []
    if front is not None:
        points.append(point(front.node))
    if book.root is None or not book.root.children:
        points.append(point(sections_list[0].node))
    else:
        points.extend(point(child) for child in book.root.children)

    return f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
<head>
<meta name="dtb:uid" content="{_esc(identifier)}"/>
<meta name="dtb:depth" content="2"/>
<meta name="dtb:totalPageCount" content="0"/>
<meta name="dtb:maxPageNumber" content="0"/>
</head>
<docTitle><text>{_esc(book.title or book.document.path.stem)}</text></docTitle>
<navMap>{"".join(points)}</navMap>
</ncx>
"""


def _opf(
    book: Book,
    book_title: str,
    identifier: str,
    modified: str,
    chapter_filenames: list[str],
    has_front: bool = False,
    cover_file: str | None = None,
    cover_media: str | None = None,
) -> str:
    manifest = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="style.css" media-type="text/css"/>',
        '<item id="title" href="text/title.xhtml" media-type="application/xhtml+xml"/>',
    ]
    if has_front:
        manifest.append(
            '<item id="front" href="text/front.xhtml" media-type="application/xhtml+xml"/>'
        )
    for index, filename in enumerate(chapter_filenames, 1):
        manifest.append(
            f'<item id="ch{index}" href="text/{filename}" media-type="application/xhtml+xml"/>'
        )
    cover_meta = ""
    if cover_file and cover_media:
        manifest.append(
            f'<item id="cover-image" href="{cover_file}" media-type="{cover_media}" properties="cover-image"/>'
        )
        manifest.append(
            '<item id="coverpage" href="text/cover.xhtml" media-type="application/xhtml+xml"/>'
        )
        cover_meta = '<meta name="cover" content="cover-image"/>'
    spine = ['<itemref idref="coverpage"/>' if cover_file else '<itemref idref="title"/>']
    if cover_file:
        spine.append('<itemref idref="title"/>')
    if has_front:
        spine.append('<itemref idref="front"/>')
    for index in range(1, len(chapter_filenames) + 1):
        spine.append(f'<itemref idref="ch{index}"/>')

    creator = (
        f"<dc:creator>{_esc(book.author)}</dc:creator>" if book.author else ""
    )
    language = "zh-CN"
    return f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="{language}">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="bookid">{_esc(identifier)}</dc:identifier>
<dc:title>{_esc(book_title)}</dc:title>
<dc:language>{language}</dc:language>
{creator}
<meta property="dcterms:modified">{modified}</meta>
{cover_meta}
</metadata>
<manifest>
{"".join(manifest)}
</manifest>
<spine toc="ncx">
{"".join(spine)}
</spine>
</package>
"""
