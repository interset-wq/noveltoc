"""Human-editable JSONL index files and profile learning."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .detect import Candidate, DetectionResult, _label_parts, _normalize_depth
from .model import Heading
from .profile import LabelRule, PatternRule, Profile
from .reader import Document


@dataclass(slots=True)
class IndexEntry:
    line_no: int
    title: str = ""
    level: int = 2
    confidence: float = 1.0
    kind: str = "chapter"
    reason: str = "manual"
    source: str = "index"

    def to_dict(self) -> dict:
        data = {
            "line": self.line_no,
            "level": self.level,
            "title": self.title,
        }
        if self.confidence != 1.0:
            data["confidence"] = round(self.confidence, 3)
        if self.kind != "chapter":
            data["kind"] = self.kind
        if self.reason != "manual":
            data["reason"] = self.reason
        if self.source != "index":
            data["source"] = self.source
        return data

    @classmethod
    def from_dict(cls, data: dict) -> IndexEntry:
        line_no = data.get("line", data.get("line_no"))
        if line_no is None:
            raise ValueError("index entry is missing 'line'")
        return cls(
            line_no=int(line_no),
            title=str(data.get("title", "")).strip(),
            level=int(data.get("level", 2)),
            confidence=float(data.get("confidence", 1.0)),
            kind=str(data.get("kind", "chapter")),
            reason=str(data.get("reason", "manual")),
            source=str(data.get("source", "index")),
        )


def _candidate_dict(candidate: Candidate) -> dict:
    data = {
        "line": candidate.line_no,
        "level": candidate.level,
        "title": candidate.title,
        "confidence": round(candidate.score, 3),
        "kind": candidate.kind,
        "reason": candidate.reason,
        "source": "auto",
    }
    if candidate.number is not None:
        data["number"] = candidate.number
    return data


def write_index(
    document: Document,
    result: DetectionResult,
    path: str | Path,
    include_rejected: bool = True,
    max_rejected: int = 2000,
    wide: bool = False,
) -> Path:
    """Write an editable JSONL index.

    ``wide`` writes *every* surviving candidate as a live entry (no ``#``), so a
    book the detector cannot decide on becomes a checklist: delete the lines
    that are not titles and apply.  Recall first, precision by hand.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    accepted = {heading.line_no: heading for heading in result.headings}
    if wide:
        pool = [
            candidate
            for candidate in result.candidates
            if candidate.line_no not in accepted and candidate.score > 0
        ]
        pool.sort(key=lambda item: item.line_no)
        pool = pool[:max_rejected]
    else:
        pool = []
    rejected: list[Candidate] = []
    if include_rejected and not wide:
        rejected = [
            candidate
            for candidate in result.candidates
            if candidate.line_no not in accepted and candidate.score > 0
        ]
        rejected.sort(key=lambda item: item.line_no)
        rejected = rejected[:max_rejected]

    lines = [
        "# noveltoc index v1",
        f"# book: {document.title}",
        f"# author: {document.author}",
        f"# encoding: {document.encoding}",
        f"# depth: {result.depth}",
        "# 用法：删除某行 = 排除该标题；去掉行首的 '# ' = 纳入候选；",
        "#       可直接修改 title / level；新增行只需提供 line（和可选的 title、level）。",
        "# 示例：{\"line\": 123, \"level\": 2, \"title\": \"自定义章节名\"}",
    ]
    if wide:
        lines.append(
            f"# 宽候选模式：{len(pool) + len(result.headings)} 条候选都视为标题，"
            "删掉不是标题的行后再 apply"
        )
    for heading in result.headings:
        entry = IndexEntry(
            line_no=heading.line_no,
            title=heading.title,
            level=heading.level,
            confidence=heading.confidence,
            kind=heading.kind,
            reason=heading.reason,
            source="auto",
        )
        lines.append(json.dumps(entry.to_dict(), ensure_ascii=False))
    for candidate in pool:
        entry = IndexEntry(
            line_no=candidate.line_no,
            title=candidate.title,
            level=2 if candidate.level == 2 else candidate.level,
            confidence=max(candidate.score, 0.5),
            kind="chapter",
            reason="candidate",
            source="auto",
        )
        lines.append(json.dumps(entry.to_dict(), ensure_ascii=False))
    for candidate in rejected:
        lines.append("# " + json.dumps(_candidate_dict(candidate), ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def load_index(path: str | Path) -> list[IndexEntry]:
    path = Path(path)
    entries: list[IndexEntry] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{number}: invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise TypeError(f"{path}:{number}: index entry must be a JSON object")
        try:
            entries.append(IndexEntry.from_dict(data))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{path}:{number}: {exc}") from exc
    return entries


def apply_index(
    document: Document,
    entries: list[IndexEntry],
    depth: int | str = "keep",
) -> list[Heading]:
    by_line: dict[int, IndexEntry] = {}
    for entry in entries:
        if entry.line_no < 1 or entry.line_no > len(document.lines):
            raise ValueError(
                f"line {entry.line_no} is outside 1..{len(document.lines)}"
            )
        by_line[entry.line_no] = entry

    headings: list[Heading] = []
    for line_no in sorted(by_line):
        entry = by_line[line_no]
        source_line = document.line(line_no)
        clean = re.sub(r"[ \t]+", " ", source_line.text.replace("\u3000", " ")).strip()
        title = entry.title or clean
        if not title:
            continue
        headings.append(
            Heading(
                line_no=line_no,
                title=title,
                level=entry.level,
                confidence=entry.confidence,
                reason=entry.reason,
                kind=entry.kind,
                source=entry.source,
                char_offset=source_line.start,
            )
        )

    if depth != "keep":
        _normalize_depth(headings, depth)
    return headings


_NUM_SEP_PATTERNS = (
    (re.compile(r"^\d+\s*[：:]"), r"^\d+\s*[：:]\s*.+$", 2, 0.88),
    (re.compile(r"^\d+\s*[.．]"), r"^\d+\s*[.．]\s*.+$", 2, 0.86),
    (re.compile(r"^\d+\s*[、]"), r"^\d+\s*[、]\s*.+$", 2, 0.84),
)


def learn_profile(
    document: Document,
    entries: list[IndexEntry],
    result: DetectionResult | None = None,
) -> Profile:
    accepted = [entry for entry in entries if entry.line_no > 0]
    if not accepted:
        return Profile()

    title_lengths = [len(entry.title) for entry in accepted if entry.title]
    title_len = (min(title_lengths), max(title_lengths)) if title_lengths else None

    volume_words = Counter()
    for entry in accepted:
        if entry.level == 1:
            for word in ("卷", "部", "篇", "集"):
                if word in entry.title:
                    volume_words[word] += 1

    separator_counts: Counter[int] = Counter()
    for entry in accepted:
        text = entry.title.strip()
        for index, (detector, _regex, level, _score) in enumerate(_NUM_SEP_PATTERNS):
            if detector.match(text):
                separator_counts[index] += 1
                break

    patterns: list[PatternRule] = []
    for index, count in separator_counts.items():
        if count < 3:
            continue
        _detector, regex, level, score = _NUM_SEP_PATTERNS[index]
        patterns.append(PatternRule(regex=regex, level=level, score=score))

    # Learn a conservative prefix rule for recurring unnumbered titles, e.g.
    # "Episode 3" / "幕间：xxx".  Only prefixes seen at least 3 times are kept.
    prefix_counts: Counter[str] = Counter()
    prefix_levels: dict[str, int] = {}
    for entry in accepted:
        if _is_builtin_title(entry.title):
            continue
        prefix = _title_prefix(entry.title)
        if prefix:
            prefix_counts[prefix] += 1
            prefix_levels[prefix] = entry.level
    for prefix, count in prefix_counts.items():
        if count < 3 or len(prefix) < 2:
            continue
        patterns.append(
            PatternRule(
                regex="^" + re.escape(prefix) + r"\s*\S",
                level=prefix_levels[prefix],
                score=0.66,
                kind="chapter",
            )
        )

    blacklist: list[str] = []
    if result is not None:
        accepted_lines = {entry.line_no for entry in accepted}
        for heading in result.headings:
            if heading.line_no not in accepted_lines and heading.title:
                blacklist.append(heading.title)
    blacklist = list(dict.fromkeys(blacklist))[:500]

    # 作者自创的编号样式（Day.1 / Ep12 / 幕三）：只要同一前缀出现 ≥3 次就固化成
    # label 规则，下次 detect 时这些家族只需 3 次命中即可成立。
    label_counts: Counter[str] = Counter()
    label_levels: dict[str, int] = {}
    label_stems: dict[str, str] = {}
    for entry in accepted:
        if not entry.title or _is_builtin_title(entry.title):
            continue
        parts = _label_parts(entry.title)
        if parts is None:
            continue
        stem, _number, _rest = parts
        key = stem.lower()
        label_counts[key] += 1
        label_levels.setdefault(key, entry.level)
        label_stems.setdefault(key, stem)
    labels = [
        LabelRule(stem=label_stems[key], level=label_levels[key])
        for key, count in label_counts.items()
        if count >= 3 and 1 <= len(key) <= 12
    ]

    return Profile(
        patterns=patterns,
        labels=labels,
        blacklist=blacklist,
        title_len=title_len,
        volume_keywords=[word for word, _ in volume_words.most_common()],
    )


_BUILTIN_PREFIXES = (
    "第",
    "序章",
    "序言",
    "序幕",
    "楔子",
    "引子",
    "引言",
    "前言",
    "尾声",
    "终章",
    "终篇",
    "大结局",
    "番外",
    "外传",
    "后记",
    "上架感言",
    "完本感言",
    "卷",
    "[卷名]",
)


def _is_builtin_title(title: str) -> bool:
    text = title.strip()
    if not text:
        return True
    if text[0].isdigit() or text[0] in "０１２３４５６７８９":
        return True
    return text.startswith(_BUILTIN_PREFIXES)


def _title_prefix(title: str) -> str:
    text = title.strip()
    match = re.match(r"^([^\d０-９零一二三四五六七八九十百千万：:、.．]{2,10})", text)
    if not match:
        return ""
    prefix = match.group(1).strip()
    if len(prefix) < 2 or len(prefix) > 8:
        return ""
    return prefix
