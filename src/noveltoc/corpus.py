"""Corpus tooling: base cleanup, fragmenting, chapter stats, golden derivation."""

from __future__ import annotations

import json
import random
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from .detect import int_to_cn

CORPUS_DIR = Path("corpus")

# 疑似标题行：用于把 heading 从碎片池中剔除（宽松匹配，宁可多剔）
_HEADING_RE = re.compile(
    r"^\s*(?:第\s*[\d一二三四五六七八九十百千万零〇两]+\s*[卷部篇章节回话折幕]"
    r"|[Vv]ol(?:\.|ume)?\s*\d+|[Cc]hapter\s*\d+|[Ee]p\d+|[Dd]ay\.\d+)"
)



def paragraph_fragments(
    text: str, heading_lines: set[int] | None = None
) -> list[dict]:
    """Split *text* into paragraph fragments, dropping heading lines.

    Unified form: one fragment = one paragraph = one line (no internal
    newlines).  Gutenberg-style hard-wrapped paragraphs (several lines joined
    by blank lines) are unwrapped; web-novel style files (one paragraph per
    line) pass through naturally.  Heading lines — matched by ``_HEADING_RE``
    or listed in *heading_lines* — are removed so no source heading leaks
    into the fragment pool.
    """
    heading_lines = heading_lines or set()
    fragments: list[dict] = []

    def flush(buf: list[str], start_line: int) -> None:
        if not buf:
            return
        joined = "".join(buf).replace("\r", "").rstrip("\n")
        if len(buf) > 1:
            # CJK 硬换行直接拼接；含拉丁字母的文本需保留单词间空格
            if re.search(r"[A-Za-z]", joined):
                joined = " ".join(joined.split())
            else:
                joined = "".join(joined.split())
        else:
            joined = joined.rstrip()
        joined = joined.strip()  # 去除段落首尾空白
        if joined:
            fragments.append(
                {"no": len(fragments), "line": start_line, "text": joined + "\n"}
            )

    buf: list[str] = []
    start_line = 1
    for i, line in enumerate(text.splitlines(keepends=True), 1):
        if i in heading_lines or _HEADING_RE.match(line):
            flush(buf, start_line)
            buf = []
            continue
        if line.strip():
            if not buf:
                start_line = i
            buf.append(line)
        else:
            flush(buf, start_line)
            buf = []
    flush(buf, start_line)
    return fragments


_AD_TEMPLATES = (
    "本书由【{site}】整理，版权归原作者所有，请支持正版！",
    "更多精彩小说，请访问 {url}",
    "【{site}】提供txt下载，最快更新，尽在{url}",
    "（完本小说尽在{site}，搜索书名即可阅读）",
    "{url} — {site}，整理不易，转载请注明出处。",
)
_AD_SITES = ("南锦在看书", "青春文学网", "笔趣联盟", "书海阁", "免费小说网")
_AD_URLS = ("www.example-novel.com", "www.example-books.net", "m.example-site.cn")


def sample_ads(rng: random.Random, n: int) -> list[str]:
    """Draw *n* ad lines from the template pool (seeded, reproducible)."""
    out = []
    for _ in range(n):
        tpl = rng.choice(_AD_TEMPLATES)
        out.append(tpl.format(site=rng.choice(_AD_SITES), url=rng.choice(_AD_URLS)))
    return out


def epub_toc(epub_path: str | Path | zipfile.ZipFile, seed: int = 0) -> dict:
    """Extract a TOC table from a human-made EPUB (toc.ncx or nav.xhtml).

    Local EPUBs are almost always hand-made, so their TOC is a high-quality
    starting point for a virtual novel's TOC table.  Titles can be rewritten
    afterwards to strip any copyrighted wording.
    """
    if isinstance(epub_path, zipfile.ZipFile):
        zf = epub_path
        zf_needs_close = False
    else:
        zf = zipfile.ZipFile(epub_path)
        zf_needs_close = True
        zf_needs_close = True

    def read(name: str) -> str:
        return zf.read(name).decode("utf-8-sig")

    def find_epub_doc(predicate) -> str | None:
        """Resolve an archive member via container.xml → OPF manifest."""
        try:
            container = ElementTree.fromstring(
                zf.read("META-INF/container.xml").decode("utf-8-sig")
            )
        except (KeyError, ElementTree.ParseError):
            return None
        cns = {"c": "urn:oasis:names:tc:opendocument:xmlns:container:1.0"}
        for rootfile in container.findall(".//c:rootfile", cns):
            opf_path = rootfile.get("full-path")
            if not opf_path:
                continue
            try:
                opf = ElementTree.fromstring(read(opf_path))
            except (KeyError, ElementTree.ParseError):
                continue
            manifest_dir = opf_path.rsplit("/", 1)[0] if "/" in opf_path else ""
            for item in opf.iter():
                if item.tag.endswith("}item") or item.tag == "item":
                    props = item.get("properties") or ""
                    if predicate(props, item.get("href") or ""):
                        href = item.get("href")
                        if href:
                            return f"{manifest_dir}/{href}" if manifest_dir else href
        return None

    def _as_nav(props: str, href: str) -> bool:
        return "nav" in props.split()

    ncx_name = next(
        (n for n in zf.namelist() if n.lower().endswith("toc.ncx")), None
    )
    if ncx_name is None:
        # EPUB3：通过 container.xml/OPF 定位 nav 文档，绝不取任意 xhtml
        ncx_name = find_epub_doc(_as_nav)
        nav_style = True
    else:
        nav_style = False
    chapters: list[dict] = []
    title = ""
    if ncx_name:
        root = ElementTree.fromstring(read(ncx_name))
        ns = {"n": "http://www.daisy.org/z3986/2005/ncx/"}
        title = "".join(root.findtext(".//n:docTitle/n:text", namespaces=ns) or "")
        nav_map = root.find("n:navMap", ns)
        if nav_map is not None:
            def walk(point, depth):
                label = point.find("n:navLabel/n:text", ns)
                text = (label.text or "").strip() if label is not None else ""
                if text:
                    chapters.append({"title": text, "level": depth})
                for child in point.findall("n:navPoint", ns):
                    walk(child, depth + 1)

            for nav_point in nav_map.findall("n:navPoint", ns):
                walk(nav_point, 1)
            # 扁平 NCX（全部同级）：按标题标签定级（卷/部/篇 → 1，其余 → 2）
            if chapters and all(c["level"] == 1 for c in chapters):
                for c in chapters:
                    c["level"] = 1 if re.search(r"[卷部篇]\s*$", c["title"]) else 2
        elif nav_style:
            nav_name = ncx_name
            root = ElementTree.fromstring(read(nav_name))
            xhtml = "http://www.w3.org/1999/xhtml"
            for li in root.iter(f"{{{xhtml}}}li"):
                a = li.find(f"{{{xhtml}}}a")
                if a is not None and (a.text or "").strip():
                    chapters.append({"title": (a.text or "").strip(), "level": 2})
    if zf_needs_close:
        zf.close()
    return {
        "title": title,
        "seed": seed,
        "chapters": chapters,
    }


def assemble_novel(toc: dict, pools: list[list[dict]]) -> tuple[str, dict]:
    """Assemble a virtual novel from a meta spec + fragment pools.

    One JSON = one book.  Two modes for the chapter plan:

    * ``toc["chapters"]`` is a **list** — an explicit TOC table (e.g. from a
      hand-made EPUB): each entry ``{"title", "level", "frags"}`` consumes
      that many fragments verbatim.
    * ``toc["chapters"]`` is an **int** — generated mode: the chapter count;
      per-chapter sizes are sampled around ``toc["chapter"]`` (``mean``/
      ``min``/``max``), optionally scaled so the body reaches
      ``toc["total_chars"]``.  Titles come from ``toc["toc_titles"]`` when
      provided, else ``第{n}章``; ``toc["volume_every"]`` inserts a level-1
      volume heading every N chapters.

    Returns ``(novel_text, golden)``; deterministic for a given spec.
    """
    rng = random.Random(toc.get("seed", 0))
    pool = [frag for p in pools for frag in p]
    if not pool:
        raise ValueError("fragment pool is empty")
    cursor = 0
    spec = toc.get("chapters")
    plan: list[tuple[str, int, int, float]] = []  # (title, level, frags, char_target)

    if isinstance(spec, list):
        for ch in spec:
            plan.append((ch["title"], int(ch.get("level", 2)), int(ch.get("frags", 1)), 0.0))
    else:
        count = int(spec)
        stats = toc.get("chapter", {})
        mean = float(stats.get("mean", 2_500))
        lo = float(stats.get("min", 300))
        hi = float(stats.get("max", 12_000))
        sizes = [min(max(rng.gauss(mean, mean * 0.2), lo), hi) for _ in range(count)]
        total_chars = toc.get("total_chars")
        if total_chars:
            scale = float(total_chars) / sum(sizes)
            sizes = [min(max(s * scale, lo), hi) for s in sizes]
        titles = toc.get("toc_titles") or []
        volume_every = int(toc.get("volume_every", 0))
        volume_no = 0
        for i in range(count):
            if volume_every and i and i % volume_every == 0:
                volume_no += 1
                plan.append((f"第{int_to_cn(volume_no)}卷", 1, 0, 0.0))
            title = titles[i] if i < len(titles) else f"第{i + 1}章"
            plan.append((title, 2, 0, sizes[i]))

    lines: list[str] = [str(toc["title"])]
    headings: list[dict] = []
    every = toc.get("ads", {}).get("every", 0)
    chapter_no = 0
    for title, level, frags, char_target in plan:
        lines.append(title)
        headings.append({"line": len(lines), "title": title, "level": level})
        if char_target > 0:
            filled = 0
            while filled < char_target:
                frag = pool[cursor % len(pool)]
                cursor += 1
                lines.append(frag["text"].rstrip("\n"))
                filled += len(frag["text"])
        else:
            for _ in range(frags):
                frag = pool[cursor % len(pool)]
                cursor += 1
                lines.append(frag["text"].rstrip("\n"))
        chapter_no += 1
        if every and chapter_no % every == 0:
            lines.extend(sample_ads(rng, 1))
        lines.append("")
    text = "\n".join(lines).rstrip("\n") + "\n"
    return text, {"title": toc["title"], "headings": headings}


def save_fragments(fragments: list[dict], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for frag in fragments:
            f.write(json.dumps(frag, ensure_ascii=False) + "\n")
    return path


def load_fragments(path: str | Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def paragraph_stats(document, sample_chars: int = 20_000) -> dict:
    """Paragraph-length stats from the head/tail *sample_chars* of a novel.

    Web-novel paragraphs are far shorter than classic literature; the assembler
    needs this distribution to generate realistic body text.  Many scraped txt
    files use single newlines with no blank lines, so when blank-line grouping
    yields huge paragraphs we fall back to per-line counting.
    """
    text = document.text
    head = text[:sample_chars]
    tail = text[-sample_chars:] if len(text) > sample_chars else ""

    def collect(parts):
        return [
            len(p.strip())
            for part in parts
            for p in part.split("\n\n")
            if p.strip()
        ]

    lengths = collect((head, tail))
    if lengths and sum(lengths) / len(lengths) > 500:
        # 硬换行文本：每个非空行就是一段
        lengths = [
            len(line.strip())
            for part in (head, tail)
            for line in part.splitlines()
            if line.strip()
        ]
    if not lengths:
        return {}
    return {
        "count": len(lengths),
        "mean": int(sum(lengths) / len(lengths)),
        "min": min(lengths),
        "max": max(lengths),
    }


def chapter_stats(document, result) -> dict:
    """Chapter-size structure of one real novel (head/tail/middle stats).

    *document* is a ``reader.Document``; *result* a ``DetectionResult`` whose
    accepted headings mark chapter starts.
    """
    lines = document.lines
    bounds = [h.line_no for h in sorted(result.headings, key=lambda h: h.line_no)]
    if not bounds:
        return {}
    sizes = []
    for i, line_no in enumerate(bounds):
        end = bounds[i + 1] if i + 1 < len(bounds) else len(lines) + 1
        chars = sum(len(l.text.strip()) for l in lines[line_no:end - 1])
        sizes.append(chars)
    head, tail = sizes[0], sizes[-1]
    middle = sizes[1:-1]
    return {
        "head": head,
        "tail": tail,
        "middle": {
            "count": len(middle),
            "mean": int(sum(middle) / len(middle)) if middle else 0,
            "min": min(middle) if middle else 0,
            "max": max(middle) if middle else 0,
        },
        "chapters": len(sizes),
        "paragraph": paragraph_stats(document),
    }


def strip_gutenberg_license(text: str) -> tuple[str, int]:
    """Strip Project Gutenberg license head/tail.

    Returns ``(body, line_offset)`` where *line_offset* is the number of
    stripped lines before the first body line.  Texts without START/END
    markers are returned unchanged (BOM removed).
    """
    text = text.lstrip("﻿")
    lines = text.splitlines(keepends=True)
    start = end = None
    for i, line in enumerate(lines):
        if start is None and "*** START OF" in line and " GUTENBERG" in line:
            start = i
        elif "*** END OF" in line and " GUTENBERG" in line:
            end = i
            break
    if start is None:
        # 无许可标记的镜像文件：剥掉文首残留的 "Language: Chinese" 行及其后的空行
        lines = text.splitlines(keepends=True)
        drop = 0
        for i, line in enumerate(lines[:5]):
            if line.strip().startswith("Language:"):
                drop = i + 1
                break
        skip = 0
        for line in lines[drop:]:
            if line.strip():
                break
            skip += 1
        drop += skip
        body = "".join(lines[drop:])
        return body, drop
    if end is None:
        # END marker not found yet (it appears *after* the body) — search from the bottom
        for i in range(len(lines) - 1, start, -1):
            if "*** END OF" in lines[i] and " GUTENBERG" in lines[i]:
                end = i
                break
    body_lines = lines[start + 1 : end] if end is not None else lines[start + 1 :]
    # START 与正文之间可能残留 "Language: Chinese" 元信息行
    meta_lines = 1 if body_lines and body_lines[0].strip().startswith("Language:") else 0
    body_lines = body_lines[meta_lines:]
    # 跳过标记后的前导空行，让 body 从第一个非空行开始
    skip = 0
    for line in body_lines:
        if line.strip():
            break
        skip += 1
    if skip:
        body = "".join(body_lines[skip:])
    else:
        body = "".join(body_lines)
    if end is not None:
        body = body.rstrip() + "\n" if body.strip() else ""
    return body, start + 1 + meta_lines + skip
