"""Corpus tooling: base cleanup, recipe-driven mutation, golden derivation."""

from __future__ import annotations

from pathlib import Path

CORPUS_DIR = Path("corpus")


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
