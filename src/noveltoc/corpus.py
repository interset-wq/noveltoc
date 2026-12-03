"""Corpus tooling: base cleanup, fragmenting, chapter stats, golden derivation."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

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
        joined = "".join(joined.split()) if len(buf) > 1 else joined.rstrip()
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
