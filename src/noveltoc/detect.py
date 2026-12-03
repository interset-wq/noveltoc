"""Heuristic two-level TOC detection for Chinese web novels."""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

from .model import Heading
from .profile import Profile
from .reader import Document

_NUM_CHARS = "0-9０-９零〇○一二三四五六七八九十百千万两壹贰叁肆伍陆柒捌玖拾佰仟萬億"
_NUM = rf"[{_NUM_CHARS}]+"

_VOL_TAG_RE = re.compile(r"^\[(?:卷名|卷|volume)\]\s*(?P<title>.+)$", re.IGNORECASE)
_VOL_RE = re.compile(
    rf"^第\s*(?P<num>{_NUM})\s*(?P<unit>[卷部篇集])"
    r"(?:(?P<sep>\s+|[:：、.．\-—]+)\s*(?P<title>.*))?$"
)
_VOL_PLAIN_RE = re.compile(
    rf"^卷\s*(?P<num>{_NUM})(?:(?P<sep>\s+|[:：、.．\-—]+)\s*(?P<title>.*))?$"
)
_VOL_UP_RE = re.compile(r"^(?P<dir>[上中下])(?P<unit>[卷部篇])(?P<rest>.*)$")

_CHAP_RE = re.compile(
    rf"^第\s*(?P<num>{_NUM})\s*(?P<unit>[章节回话話])(?P<rest>.*)$"
)
_VOL_CHAP_RE = re.compile(
    rf"^第\s*(?P<vol>{_NUM})\s*[卷部篇集]\s*[#＃]\s*"
    rf"第\s*(?P<num>{_NUM})\s*(?P<unit>[章节回话話])(?P<rest>.*)$"
)
_PREFIX_CHAP_RE = re.compile(
    rf"^(?P<prefix>[^，。！？；]{{1,30}})[：:]\s*"
    rf"第\s*(?P<num>{_NUM})\s*(?P<unit>[章节回话話])(?P<rest>.*)$"
)
_NUMERIC_RE = re.compile(
    r"^(?P<num>[0-9０-９]{1,4})\s*(?P<sep>[、.．:：~～]|\s+)\s*(?P<title>.*)$"
)
_CN_LIST_RE = re.compile(
    r"^(?P<num>[一二三四五六七八九十百千]{1,6})\s*[、.．]\s*(?P<title>.*)$"
)
_SPECIAL_RE = re.compile(
    r"^(?P<label>序章|序言|序幕|楔子|引子|引言|前言|尾声|终章|终篇|大结局|"
    r"番外篇|番外|外传|后记|完本感言|上架感言|作者的话)(?P<rest>.*)$"
)

_SEPARATOR_RE = re.compile(r"^[=\-_*~#☆★◆◇■□●○·.\s]{6,}$")
_SOUND_RE = re.compile(
    r"^[啊呀哦嗯哈呜啪叮咚当咔擦哗啦咕咚滋嘶啵咣砰唰嘟滴嗒噗呼咻嘻嘿呵嗷吼]+"
    r"[~～…\-—!！。]*$"
)
_QUOTES = set("“”‘’「」『』\"'")
_META_EXACT = {
    "简介",
    "内容简介",
    "作品简介",
    "作者",
    "作者的话",
    "版权",
    "声明",
    "免责声明",
    "更新时间",
    "字数",
    "目录",
    "正文",
    "正文：",
    "公告",
    "通知",
    "请假条",
}
_META_TITLE_WORDS = ("总结", "后记", "感言", "请假", "说明", "公告", "通知", "ps", "PS")
_META_SPECIAL = {"后记", "完本感言", "上架感言", "作者的话"}
_PROSE_PARTICLES = "的了着过吗呢吧啊呀哦嘛哈么"

_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "○": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "壹": 1,
    "贰": 2,
    "叁": 3,
    "肆": 4,
    "伍": 5,
    "陆": 6,
    "柒": 7,
    "捌": 8,
    "玖": 9,
}
_CN_UNITS = {
    "十": 10,
    "拾": 10,
    "百": 100,
    "佰": 100,
    "千": 1000,
    "仟": 1000,
    "万": 10000,
    "萬": 10000,
    "亿": 100000000,
    "億": 100000000,
}
_FULLWIDTH = str.maketrans("０１２３４５６７８９", "0123456789")


def cn_to_int(text: str) -> int | None:
    """Convert an Arabic or Chinese numeral such as ``二十六`` to an int."""
    text = text.strip().translate(_FULLWIDTH).replace("〇", "零").replace("○", "零")
    if not text:
        return None
    if text.isdigit():
        return int(text)
    total = 0
    section = 0
    number = 0
    for char in text:
        if char in _CN_DIGITS:
            number = _CN_DIGITS[char]
        elif char in _CN_UNITS:
            unit = _CN_UNITS[char]
            if unit >= 10000:
                section = (section + number) * unit
                total += section
                section = 0
                number = 0
            else:
                if number == 0:
                    number = 1
                section += number * unit
                number = 0
        else:
            return None
    return total + section + number


def _tidy(text: str) -> str:
    text = text.strip().replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = text.strip(" \t:：、.．-—·")
    return text


def _has_quotes(text: str) -> bool:
    return any(char in _QUOTES for char in text)


def _looks_like_title_reject(
    text: str, max_len: int = 40, allow_quotes: bool = False
) -> str | None:
    if len(text) > max_len:
        return "too_long"
    probe = re.sub(r"(?:…+|。{2,}|\.{3,})+$", "", text)
    if any(char in probe for char in "。；;"):
        return "sentence_punctuation"
    if not allow_quotes and _has_quotes(text):
        return "quotes"
    return None


@dataclass(slots=True)
class DetectOptions:
    min_confidence: float = 0.60
    allow_unnumbered: bool = False
    include_meta: bool = False
    profile: Profile | None = None
    # "auto" keeps two levels only when at least two volume headings exist;
    # 1 flattens everything, 2 keeps volume/chapter nesting.
    depth: int | str = "auto"


@dataclass(slots=True)
class Candidate:
    line_no: int
    raw: str
    clean: str
    title: str
    level: int
    score: float
    kind: str
    reason: str
    number: int | None = None
    family: str = ""

    @property
    def accepted(self) -> bool:
        return self.score > 0

    def to_heading(self) -> Heading:
        return Heading(
            line_no=self.line_no,
            title=self.title,
            level=self.level,
            confidence=round(self.score, 3),
            reason=self.reason,
            kind=self.kind,
            char_offset=0,
        )


@dataclass(slots=True)
class DetectionResult:
    headings: list[Heading] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    depth: int = 1


def _candidate(
    line_no: int,
    raw: str,
    clean: str,
    title: str,
    level: int,
    score: float,
    kind: str,
    reason: str,
    number: int | None = None,
    family: str = "",
) -> Candidate:
    return Candidate(
        line_no=line_no,
        raw=raw,
        clean=clean,
        title=title or clean,
        level=level,
        score=score,
        kind=kind,
        reason=reason,
        number=number,
        family=family,
    )


def _meta_score(options: DetectOptions) -> float:
    return 0.82 if options.include_meta else 0.50


_AD_MARKERS = (
    "章节前往",
    "请忙宣传",
    "手机用户",
    "最新章节",
    "请记住本书",
    "m.kan",
    "www.",
    "http://",
    "https://",
    "txt下载",
)


def _is_ad_line(text: str) -> bool:
    if text.lstrip().startswith("[img="):
        return False
    lowered = text.lower()
    if "章节" in text and ("网址" in text or "地址" in text):
        return True
    return any(marker in lowered for marker in _AD_MARKERS)


def _near_ad_block(doc: Document, index: int, radius: int = 5) -> bool:
    found = 0
    start = max(0, index - radius)
    end = min(len(doc.lines), index + radius + 1)
    for current in range(start, end):
        if _is_ad_line(doc.lines[current].text):
            found += 1
    return found >= 2


def _evaluate_line(doc: Document, index: int, options: DetectOptions) -> Candidate | None:
    line = doc.lines[index]
    raw = line.text
    stripped = raw.strip().lstrip("\ufeff").strip()
    if not stripped:
        return None

    clean = re.sub(r"[ \t]+", " ", stripped.replace("\u3000", " ")).strip()
    line_no = index + 1

    markdown = re.match(r"^#{1,6}\s+(?P<text>.+)$", clean)
    if markdown:
        clean = markdown.group("text").strip()

    if _SEPARATOR_RE.fullmatch(clean):
        return None
    if clean.startswith(("http://", "https://", "www.")):
        return None
    if clean in _META_EXACT:
        return _candidate(line_no, raw, clean, clean, 2, 0.10, "meta", "meta")
    if len(clean) > 80:
        return None

    # [卷名] 第一卷：...
    match = _VOL_TAG_RE.match(clean)
    if match:
        title = _tidy(match.group("title"))
        if title and not any(word in title for word in _META_TITLE_WORDS):
            return _candidate(line_no, raw, clean, title, 1, 0.97, "volume", "volume_tag")
        return _candidate(line_no, raw, clean, title or clean, 1, 0.0, "volume", "meta_volume")

    # 第一卷#第一章 标题
    match = _VOL_CHAP_RE.match(clean)
    if match:
        number = cn_to_int(match.group("num"))
        return _candidate(
            line_no, raw, clean, clean, 2, 0.95, "chapter", "volume_chapter",
            number, "chapter",
        )

    # 第X卷 / 第X部 / 第X篇 / 第X集
    match = _VOL_RE.match(clean)
    if match:
        number = cn_to_int(match.group("num"))
        title = _tidy(match.group("title") or "")
        if title and any(word in title for word in _META_TITLE_WORDS):
            return _candidate(
                line_no, raw, clean, title, 1, 0.0, "volume", "meta_volume", number, "volume"
            )
        reject = _looks_like_title_reject(title, 50, allow_quotes=True) if title else None
        if reject:
            return _candidate(
                line_no, raw, clean, title, 1, 0.0, "volume", reject, number, "volume"
            )
        return _candidate(
            line_no,
            raw,
            clean,
            clean,
            1,
            0.97 if title else 0.90,
            "volume",
            "volume",
            number,
            "volume",
        )

    # 卷X 标题
    match = _VOL_PLAIN_RE.match(clean)
    if match:
        number = cn_to_int(match.group("num"))
        title = _tidy(match.group("title") or "")
        if title and any(word in title for word in _META_TITLE_WORDS):
            return _candidate(
                line_no, raw, clean, title, 1, 0.0, "volume", "meta_volume", number, "volume"
            )
        return _candidate(
            line_no,
            raw,
            clean,
            clean,
            1,
            0.94 if title else 0.86,
            "volume",
            "volume_plain",
            number,
            "volume",
        )

    # 上卷 / 中篇 / 下卷
    match = _VOL_UP_RE.match(clean)
    if match:
        rest = match.group("rest")
        title = _tidy(rest)
        if not rest or re.match(r"^[\s:：、.．\-—]+", rest):
            return _candidate(
                line_no,
                raw,
                clean,
                clean,
                1,
                0.90,
                "volume",
                "volume_direction",
            )

    # 序章 / 楔子 / 番外 / 终章 ...
    match = _SPECIAL_RE.match(clean)
    if match:
        label = match.group("label")
        rest = match.group("rest").strip()
        if any(char in clean for char in "。；;"):
            return _candidate(line_no, raw, clean, clean, 2, 0.0, "special", "sentence_punctuation")
        if label in _META_SPECIAL:
            score = _meta_score(options)
            return _candidate(
                line_no, raw, clean, clean, 2, score, "meta", "meta_special"
            )
        return _candidate(
            line_no,
            raw,
            clean,
            clean,
            2,
            0.92 if rest else 0.88,
            "special",
            "special",
        )

    # 第X章 / 第X节 / 第X回 ...
    match = _CHAP_RE.match(clean)
    if match:
        number = cn_to_int(match.group("num"))
        unit = match.group("unit")
        rest = match.group("rest")
        has_sep = bool(re.match(r"^[\s:：、.．\-—]+", rest))
        title = _tidy(rest)
        if unit == "节" and rest and not has_sep:
            return _candidate(
                line_no, raw, clean, title or clean, 2, 0.0, "chapter", "prose_after_unit",
                number, "chapter",
            )
        if not has_sep and title:
            if len(title) > 14 or any(char in title for char in "，。；！？!?"):
                return _candidate(
                    line_no, raw, clean, title, 2, 0.0, "chapter", "prose_after_unit",
                    number, "chapter",
                )
            score = 0.87
        else:
            score = 0.95 if title else 0.90
        reject = _looks_like_title_reject(title, 40, allow_quotes=has_sep)
        if reject:
            return _candidate(
                line_no, raw, clean, title or clean, 2, 0.0, "chapter", reject, number, "chapter"
            )
        if title and "作者" in title:
            return _candidate(
                line_no, raw, clean, title, 2, 0.0, "chapter", "meta", number, "chapter"
            )
        return _candidate(
            line_no,
            raw,
            clean,
            clean,
            2,
            score,
            "chapter",
            "chapter",
            number,
            "chapter",
        )

    # 卷名：第X章 标题 / 理之“觉醒” : 第1章 …
    match = _PREFIX_CHAP_RE.match(clean)
    if match:
        number = cn_to_int(match.group("num"))
        unit = match.group("unit")
        rest = match.group("rest")
        has_sep = bool(re.match(r"^[\s:：、.．\-—，,]+", rest))
        title = _tidy(rest)
        if unit == "节" and rest and not has_sep:
            return _candidate(
                line_no, raw, clean, title or clean, 2, 0.0, "chapter",
                "prose_after_unit", number, "chapter",
            )
        if not has_sep and title and (
            len(title) > 14 or any(char in title for char in "，。；！？!?")
        ):
            return _candidate(
                line_no, raw, clean, title, 2, 0.0, "chapter",
                "prose_after_unit", number, "chapter",
            )
        reject = _looks_like_title_reject(title, 40, allow_quotes=True)
        if reject:
            return _candidate(
                line_no, raw, clean, title or clean, 2, 0.0, "chapter",
                reject, number, "chapter",
            )
        score = 0.95 if has_sep else 0.87
        return _candidate(
            line_no, raw, clean, clean, 2, score, "chapter",
            "prefixed_chapter", number, "chapter",
        )

    # 1：标题 / 1. 标题 / 1、标题 / 01 标题 / 1~标题
    match = _NUMERIC_RE.match(clean)
    if match:
        number = cn_to_int(match.group("num"))
        raw_title = match.group("title")
        title = _tidy(raw_title)
        reason = _numeric_reject_reason(title)
        if not reason and raw_title.lstrip().startswith((".", "．", "、", ":", "：", ",", "，", ";", "；", "-", "—")):
            reason = "starts_with_separator"
        if reason:
            return _candidate(
                line_no, raw, clean, title or clean, 2, 0.0, "chapter", reason,
                number, "arabic",
            )
        score = 0.55
        if "（" in title or "(" in title:
            score += 0.02
        if "，" in title or "," in title:
            score -= 0.02
        return _candidate(
            line_no, raw, clean, clean, 2, score, "chapter", "numeric", number, "arabic"
        )

    # 一、标题
    match = _CN_LIST_RE.match(clean)
    if match:
        number = cn_to_int(match.group("num"))
        title = _tidy(match.group("title"))
        reason = _numeric_reject_reason(title)
        if reason:
            return _candidate(
                line_no, raw, clean, title or clean, 2, 0.0, "chapter", reason,
                number, "cnlist",
            )
        return _candidate(
            line_no, raw, clean, clean, 2, 0.55, "chapter", "cn_list", number, "cnlist"
        )

    # Learned patterns from a previous human-corrected index.
    if options.profile:
        for rule in options.profile.patterns:
            pattern = rule.compile()
            if pattern is None or not pattern.match(clean):
                continue
            title = _tidy(clean)
            if options.profile.blacklist and (
                title in options.profile.blacklist or clean in options.profile.blacklist
            ):
                return _candidate(
                    line_no, raw, clean, title, rule.level, 0.0, rule.kind, "blacklist"
                )
            return _candidate(
                line_no, raw, clean, title, rule.level, rule.score, rule.kind, "profile"
            )

    if options.allow_unnumbered:
        candidate = _unnumbered_candidate(doc, index, options)
        if candidate is not None:
            return candidate

    return None


def _numeric_reject_reason(title: str) -> str | None:
    if not title:
        return "empty_title"
    if len(title) > 30:
        return "too_long"
    if not re.search(r"[\u3400-\u9fff\uf900-\ufaff]", title):
        return "no_cjk"
    if title[0] in "、.．:：,，;；-—":
        return "starts_with_separator"
    if any(char in title for char in "%。；;"):
        return "sentence_punctuation"
    if _has_quotes(title):
        return "quotes"
    if title.endswith(("，", ",")):
        return "sentence_punctuation"
    return None


def _unnumbered_candidate(
    doc: Document, index: int, options: DetectOptions
) -> Candidate | None:
    line = doc.lines[index]
    clean = re.sub(r"[ \t]+", " ", line.text.strip().replace("\u3000", " ")).strip()
    if not (2 <= len(clean) <= 20):
        return None
    if any(char in clean for char in "。！？；：，、,.!?;:“”‘’「」『』【】()（）%…"):
        return None
    if clean.startswith(("第", "http", "www.")):
        return None
    if _SOUND_RE.fullmatch(clean):
        return None
    if clean in _META_EXACT:
        return None
    if clean[-1] in _PROSE_PARTICLES and not any(x in clean for x in ("（上）", "（下）", "（中）")):
        return None

    before = index > 0 and doc.lines[index - 1].blank
    after = index + 1 < len(doc.lines) and doc.lines[index + 1].blank
    score = 0.35
    if before:
        score += 0.15
    if after:
        score += 0.15
    if len(clean) <= 12:
        score += 0.05
    if not any(char in clean for char in "的地得了着过"):
        score += 0.03
    if any(token in clean for token in ("（上）", "（下）", "（中）", "(上)", "(下)", "(中)")):
        score += 0.10
    if "·" in clean or "・" in clean:
        score += 0.04

    profile = options.profile
    if profile and profile.title_len:
        low, high = profile.title_len
        if not (low <= len(clean) <= high):
            score -= 0.15
    if profile and profile.blacklist and clean in profile.blacklist:
        return _candidate(index + 1, line.text, clean, clean, 2, 0.0, "chapter", "blacklist")

    if not (before and after):
        score = min(score, 0.55)

    return _candidate(index + 1, line.text, clean, clean, 2, min(score, 0.86), "chapter", "unnumbered")


def _validate_sequences(candidates: list[Candidate]) -> None:
    """Promote candidates that form a plausible increasing chapter sequence.

    Chapter numbers are allowed to restart (many authors restart per arc or per
    volume), so a reset starts a new run instead of invalidating everything.
    """
    boundaries = sorted(
        candidate.line_no for candidate in candidates if candidate.level == 1 and candidate.score >= 0.6
    )
    segments: list[list[Candidate]] = []
    current: list[Candidate] = []
    boundary_index = 0
    for candidate in sorted(candidates, key=lambda item: item.line_no):
        while boundary_index < len(boundaries) and candidate.line_no > boundaries[boundary_index]:
            segments.append(current)
            current = []
            boundary_index += 1
        current.append(candidate)
    segments.append(current)

    for segment in segments:
        for family in ("chapter", "arabic", "cnlist"):
            items = [
                candidate
                for candidate in segment
                if candidate.family == family and candidate.number is not None and candidate.score >= 0.5
            ]
            if not items:
                continue
            runs: list[list[Candidate]] = []
            current_run: list[Candidate] = [items[0]]
            for previous, item in itertools.pairwise(items):
                if item.number is not None and previous.number is not None and item.number <= previous.number:
                    runs.append(current_run)
                    current_run = [item]
                else:
                    current_run.append(item)
            runs.append(current_run)

            for run in runs:
                if len(run) < 3:
                    continue
                increasing = sum(
                    1
                    for a, b in itertools.pairwise(run)
                    if a.number is not None and b.number is not None and b.number > a.number
                )
                ratio = increasing / (len(run) - 1)
                dense = all(
                    b.line_no - a.line_no <= 2 for a, b in itertools.pairwise(run)
                )
                if ratio >= 0.8:
                    for candidate in run:
                        candidate.score = max(candidate.score, 0.95)
                elif dense:
                    for candidate in run:
                        candidate.score = min(candidate.score, 0.40)
                        if candidate.reason != "meta_volume":
                            candidate.reason = "unordered_list"


def _drop_toc_listings(candidates: list[Candidate], threshold: float) -> None:
    accepted = [candidate for candidate in candidates if candidate.score >= threshold]
    if len(accepted) < 6:
        return
    line_map: dict[str, list[int]] = {}
    for candidate in accepted:
        line_map.setdefault(candidate.title, []).append(candidate.line_no)

    runs: list[list[Candidate]] = []
    for candidate in sorted(accepted, key=lambda item: item.line_no):
        if runs and candidate.line_no - runs[-1][-1].line_no <= 2:
            runs[-1].append(candidate)
        else:
            runs.append([candidate])

    for run in runs:
        if len(run) < 6:
            continue
        end = run[-1].line_no
        repeated = sum(
            1 for candidate in run if any(line > end for line in line_map.get(candidate.title, ()))
        )
        if repeated / len(run) >= 0.6:
            for candidate in run:
                if any(line > candidate.line_no for line in line_map.get(candidate.title, ())):
                    candidate.score = 0.0
                    candidate.reason = "toc_listing"


_BARE_VOLUME_RE = re.compile(
    rf"^(?:第\s*{_NUM}\s*[卷部篇集]|卷\s*{_NUM}|[上中下][卷部篇])$"
)


def _flatten_volume(volume: Heading) -> bool:
    """Return False when a bare volume marker should be dropped when flattening."""
    volume.level = 2
    return not _BARE_VOLUME_RE.fullmatch(volume.title.strip())


def _normalize_depth(headings: list[Heading], depth: int | str) -> int:
    """Decide whether the book is one-level or two-level.

    Flat TOCs are still the mainstream (Qidian, Fanqie), so ``auto`` only keeps
    volumes when there are at least two of them and enough chapters to make
    nesting useful.  A single stray ``第一卷`` therefore does not turn a flat
    book into a fake two-level tree.  Users can force a depth with ``--depth``.
    """
    if depth == 1:
        kept = [
            heading
            for heading in headings
            if heading.level != 1 or _flatten_volume(heading)
        ]
        headings[:] = kept
        return 1
    if depth == 2:
        return 2 if any(heading.level == 1 for heading in headings) else 1

    volumes = [heading for heading in headings if heading.level == 1]
    chapters = [heading for heading in headings if heading.level >= 2]
    flatten = len(volumes) < 2 or not chapters
    if not flatten and len(volumes) > max(2, int(len(chapters) * 0.5)):
        flatten = True
    if flatten:
        kept = [
            heading
            for heading in headings
            if heading.level != 1 or _flatten_volume(heading)
        ]
        headings[:] = kept
        return 1
    return 2


def detect(
    document: Document,
    options: DetectOptions | None = None,
) -> DetectionResult:
    options = options or DetectOptions()
    candidates: list[Candidate] = []
    blacklist = set(options.profile.blacklist) if options.profile else set()
    for index in range(len(document.lines)):
        candidate = _evaluate_line(document, index, options)
        if candidate is None:
            continue
        if blacklist and candidate.title in blacklist:
            candidate.score = 0.0
            candidate.reason = "blacklist"
        if _near_ad_block(document, index):
            candidate.score = 0.0
            candidate.reason = "ad"
        candidates.append(candidate)

    _validate_sequences(candidates)
    _drop_toc_listings(candidates, options.min_confidence)

    headings: list[Heading] = []
    seen_volumes: set[str] = set()
    for candidate in sorted(candidates, key=lambda item: item.line_no):
        if candidate.score < options.min_confidence:
            continue
        # Authors sometimes re-announce a volume mid-way; merge those instead of
        # creating duplicate volume nodes.  Chapter titles must not be deduped:
        # many scraped books restart numbering per arc ("第一章" appears again).
        if candidate.level == 1:
            if candidate.title in seen_volumes:
                continue
            seen_volumes.add(candidate.title)
        heading = candidate.to_heading()
        heading.confidence = round(candidate.score, 3)
        headings.append(heading)

    depth = _normalize_depth(headings, options.depth)
    return DetectionResult(headings=headings, candidates=candidates, depth=depth)
