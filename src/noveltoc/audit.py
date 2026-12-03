"""Audit generated ``.toc.jsonl`` indexes for suspicious TOC structure.

The audit is the quality gate of the collect-TOC workflow: it scans indexes
written by :mod:`noveltoc.indexfile` and flags the anomalies that usually mean
either a bad detection or a malformed book:

* chapter-number gaps (第3章 → 第7章) and repeated numbers;
* duplicate titles;
* accepted entries with low confidence;
* books with suspiciously few chapters;
* rejected candidates worth a second look (counted, not listed).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .detect import cn_to_int

_NUM_RE = re.compile(r"第\s*([0-9０-９零〇○一二三四五六七八九十百千万两]+)\s*[章节回话卷]")
_LEAD_NUM_RE = re.compile(r"^\s*[（(]?(\d{1,5})(?:[)）]|\s|[.．:：、~～-])")
_LOW_CONFIDENCE = 0.70
_MIN_CHAPTERS = 40


@dataclass(slots=True)
class AuditReport:
    path: Path
    chapters: int = 0
    volumes: int = 0
    rejected: int = 0
    low_confidence: int = 0
    number_gaps: int = 0
    duplicate_numbers: int = 0
    duplicate_titles: int = 0
    gap_samples: list[str] = field(default_factory=list)
    dup_title_samples: list[str] = field(default_factory=list)

    @property
    def issues(self) -> list[str]:
        found: list[str] = []
        if self.low_confidence:
            found.append(f"低置信度条目 x{self.low_confidence}")
        if self.number_gaps:
            found.append(f"章号跳变 x{self.number_gaps}")
        if self.duplicate_numbers:
            found.append(f"章号重复 x{self.duplicate_numbers}")
        if self.duplicate_titles:
            found.append(f"重复标题 x{self.duplicate_titles}")
        if self.chapters < _MIN_CHAPTERS:
            found.append(f"章节数偏少({self.chapters})")
        return found


def _entry_number(title: str) -> int | None:
    m = _LEAD_NUM_RE.match(title) or _NUM_RE.search(title)
    if not m:
        return None
    return cn_to_int(m.group(1))


def _parse_index(path: Path) -> tuple[list[dict], list[dict]]:
    """Split a .toc.jsonl into (live entries, commented-out rejected candidates)."""
    live: list[dict] = []
    rejected: list[dict] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            payload = line[1:].strip()
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                continue  # 头部注释（# noveltoc index v1 等）
            if isinstance(data, dict):
                rejected.append(data)
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            live.append(data)
    return live, rejected


def audit_index(path: Path) -> AuditReport:
    report = AuditReport(path=path)
    live, rejected = _parse_index(path)
    report.rejected = len(rejected)

    numbers: list[int] = []
    titles: list[str] = []
    for entry in live:
        level = int(entry.get("level", 2))
        title = str(entry.get("title", ""))
        confidence = float(entry.get("confidence", 1.0))
        if level >= 2:
            report.chapters += 1
            numbers.append(_entry_number(title) or 0)
            titles.append(title)
            if confidence < _LOW_CONFIDENCE:
                report.low_confidence += 1
        else:
            report.volumes += 1
    # 章号唯一化后找跳变与重复（0 表示标题里没有可提取的编号，跳过）。
    # 注意：网文常按卷重新编号（全书出现 12 个「第一章」是正常形态），
    # 因此只有「相邻条目同号」才算检测错误的重复。
    prev_num: int | None = None
    ordered: list[int] = []
    for num in numbers:
        if not num:
            continue
        ordered.append(num)
        if num == prev_num:
            report.duplicate_numbers += 1
        prev_num = num
    for prev, cur in zip(ordered, ordered[1:]):
        if cur - prev > 1:
            report.number_gaps += 1
            if len(report.gap_samples) < 3:
                report.gap_samples.append(f"{prev}→{cur}")
    title_counts: dict[str, int] = {}
    for title in titles:
        title_counts[title] = title_counts.get(title, 0) + 1
    dups = [(t, c) for t, c in title_counts.items() if c > 1]
    report.duplicate_titles = len(dups)
    report.dup_title_samples = [t for t, _ in sorted(dups, key=lambda x: -x[1])[:3]]
    return report


def audit_paths(paths: list[Path]) -> list[AuditReport]:
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(p.glob("*.toc.jsonl")))
        elif p.suffix == ".jsonl":
            files.append(p)
    return [audit_index(f) for f in files]


def format_report(reports: list[AuditReport]) -> str:
    lines: list[str] = []
    flagged = 0
    for r in reports:
        issues = r.issues
        if issues:
            flagged += 1
            lines.append(f"[!] {r.path}  章节数={r.chapters} 卷={r.volumes} 候选={r.rejected}")
            for issue in issues:
                lines.append(f"    - {issue}")
            if r.gap_samples:
                lines.append(f"    - 跳变示例: {', '.join(r.gap_samples)}")
            if r.dup_title_samples:
                lines.append(f"    - 重复标题示例: {', '.join(r.dup_title_samples)}")
    summary = f"scanned={len(reports)} flagged={flagged} clean={len(reports) - flagged}"
    lines.insert(0, summary)
    return "\n".join(lines)
