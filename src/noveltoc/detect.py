"""Heuristic two-level TOC detection for Chinese web novels."""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

from .model import Heading
from .profile import Profile
from .reader import Document
from .rules import load_rules, num_class

# 标签形态（第X章/卷X/1、标题……）全部来自 rules.json——一份可审计、可编辑的
# 规则数据（借鉴 legado txtTocRule）：一条规则一种形态，enable 控制是否参与匹配。
_NUM_CHARS = num_class()
_NUM = rf"[{_NUM_CHARS}]+"

_RULES = load_rules()
_NEVER_MATCH = re.compile(r"(?!x)x")


def _rule_pattern(rule_id: str) -> re.Pattern[str]:
    """Compiled pattern of a rule; disabled rules compile to never-match."""
    rule = _RULES[rule_id]
    return rule.pattern if rule.enable else _NEVER_MATCH


_VOL_TAG_RE = _rule_pattern("volume_tag")
_VOL_RE = _rule_pattern("volume")
_VOL_PLAIN_RE = _rule_pattern("volume_plain")
_VOL_UP_RE = _rule_pattern("volume_up")
_BRACKET_VOL_RE = _rule_pattern("bracket_volume")
_VOL_CHAP_RE = _rule_pattern("volume_chapter")
_CHAP_RE = _rule_pattern("chapter")
_PREFIX_CHAP_RE = _rule_pattern("prefixed_chapter")
_NUMERIC_RE = _rule_pattern("numeric")
_CN_LIST_RE = _rule_pattern("cn_list")
_SPECIAL_RE = _rule_pattern("special")
_NOISY_CHAP_RE = _rule_pattern("noisy_chapter")
_CHAP_NO_UNIT_RE = _rule_pattern("chapter_no_unit")
_BURIED_CHAP_RE = _rule_pattern("buried_chapter")

# 抓取工具会在行首留下结构标记：「[WEB] 第一期 标题」「[VOLUME] 第一卷 …」「[IMAGE] 001.jpg」
_COLLECT_TAG_RE = re.compile(
    r"^\[\s*(?P<tag>WEB|IMAGE|IMG|PIC|AUTHOR|INTRO|TITLE|CONTENT)\s*\]\s*", re.IGNORECASE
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
# 数字编号条目里真正像公告的关键词。这里刻意不用「说明」「总结」这类词，
# 否则「59. 伯兰妮的使用说明书」会被误伤。
_META_NUMERIC_WORDS = ("感言", "公告", "请假", "通知", "上架", "完本", "作者的话", "ps", "PS")
# 整条标题就是公告时才算 meta；「第九章 月票加更」这种带剧情名的后缀不算。
_META_PREFIX_WORDS = (
    "上架",
    "完结感言",
    "完本感言",
    "作者的话",
    "请假",
    "公告",
    "通知",
    "更新计划",
    "月末",
    "月初",
    "悬赏",
    "加更",
    "月票",
    "求票",
    "中奖",
    "人设",
    "ai人设",
    "万收",
    "求订阅",
    "求收藏",
    "双开",
    "新书",
)


def _is_meta_block(title: str) -> bool:
    return title.startswith(_META_PREFIX_WORDS) or title in _META_EXACT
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


# 章节标题常以「。（角色名）」收尾（如「父亲、牧人。（小蓝）」），句号本身
# 并不代表这是一句正文，判断标点前先把这段说话人后缀摘掉。
_SPEAKER_TAIL_RE = re.compile(r"。[\"”’]?\s*（[^（）()]{1,10}）$")

# 反爬水印会在行首甩一两个符号：「?·第二百五十八章 标题」「🍎 第90章 标题」。
# 这些符号没有语义，但不能顺手吃掉引号/括号——那是标题自身的结构。
_JUNK_PREFIX_KEEP = "“”‘’「」『』《》\"'（）()【】[]{}<>"


def _strip_junk_prefix(text: str) -> str:
    index = 0
    while index < 3 and index < len(text):
        char = text[index]
        if char.isalnum() or "\u3400" <= char <= "\u9fff" or char in _JUNK_PREFIX_KEEP:
            break
        index += 1
    remainder = text[index:].strip()
    return remainder or text

# 章号被水印搅乱：「第二百三yi另（七）捌泗企是邬流十章 标题」，或干脆丢了「第」
# （形态定义见 rules.json: noisy_chapter / chapter_no_unit / buried_chapter）

# 作者自创的编号样式太多，不可能穷举：「Day.1 神秘压感笔」「Ep12 标题」「幕三 转场」
# 「#7 起点」「第一幕 开场」…… 这里只描述"一个短前缀 + 一个数字 + 一段短标题"的
# 形状，具体是不是标题由重复次数和编号走势决定（见 _detect_custom_labels）。
_STEM_RE = re.compile(r"[A-Za-z\u3400-\u9fff][A-Za-z\u3400-\u9fff ]{0,11}")
_CJK_NUM_CHARS = "零〇○一二三四五六七八九十百千两"
_CUSTOM_NUM_RE = re.compile(r"(\d{1,4}|[0-9０-９]{1,4}|[零〇○一二三四五六七八九十百千两]{1,8})")
_SEP_CHARS = ".．·•:：、-—_/|#＃"
_REST_JUNK = " \t\u3000.．·•:：、-—_|#＃"


def _label_parts(text: str) -> tuple[str, int, str] | None:
    """Split an author-invented heading line into ``(stem, number, rest)``.

    ``Day.1 神秘压感笔`` → ``("Day", 1, "神秘压感笔")``;
    ``Ep12 标题`` → ``("Ep", 12, "标题")``;
    ``幕三 转场`` → ``("幕", 3, "转场")``。

    正文里的 ``2019年3月``、``我3个人`` 这类行不能进来：前缀不能以数字开头，
    没有分隔符时前缀必须至少 2 个字（``Ep12``、``节拍１`` 那种写法）。
    """
    text = text.strip()
    if text[:1] in ("#", "＃"):
        stem, pos, has_sep, glued = text[0], 1, True, False
    else:
        stem_match = _STEM_RE.match(text)
        if not stem_match:
            return None
        full = stem_match.group(0).rstrip()
        # 「幕三 转场」：中文数字会被 _STEM_RE 一并吃掉，得在这里切断
        cut = len(full)
        for offset, char in enumerate(full):
            if char in _CJK_NUM_CHARS:
                cut = offset
                break
        stem = full[:cut].rstrip()
        if not stem or " " in stem:
            return None
        glued = cut < len(full)
        pos = cut if glued else len(full)
        has_sep = pos < len(text) and text[pos] in _SEP_CHARS
        if has_sep:
            pos += 1
    while pos < len(text) and text[pos] in " \t\u3000":
        pos += 1
    num_match = _CUSTOM_NUM_RE.match(text, pos)
    if not num_match:
        return None
    token = num_match.group(1)
    if token[0].isdigit() or token[0] in "０１２３４５６７８９":
        number = int(token)
    else:
        number = cn_to_int(token)
        if not number:
            return None
    pos = num_match.end()
    rest = text[pos:].lstrip(_REST_JUNK).strip()
    if not stem or stem[0].isdigit():
        return None
    if not has_sep and not glued and len(stem) < 2:
        return None
    if not rest or len(rest) > 40 or rest.isdigit():
        return None
    if any(char in rest for char in "；;"):
        return None
    if not re.search(r"[A-Za-z\u3040-\u30ff\u3400-\u9fff]", rest) and not re.search(r"[？！?!]", rest):
        return None
    return stem, number, rest

# 卷号前缀之后被水印挤到行中的章号（「第一卷 : 某某网 第九十一章 标题」）
# （形态定义见 rules.json: buried_chapter）


def _looks_like_title_reject(
    text: str,
    max_len: int = 40,
    allow_quotes: bool = False,
    allow_trailing_period: bool = False,
) -> str | None:
    if len(text) > max_len:
        return "too_long"
    probe = _SPEAKER_TAIL_RE.sub("", text)
    probe = re.sub(r"(?:…+|。{2,}|\.{3,})+$", "", probe)
    # 「第38章：受不了了，和秦黛爆了。」——编号与标题之间有分隔符时，
    # 标题本身以句号收尾是作者习惯，不该当成正文
    if allow_trailing_period and probe.endswith("。"):
        probe = probe[:-1]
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
    # 宽候选模式：宁可多收，把「可能是标题」的行全部交给索引，由人来删
    wide: bool = False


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

    # 水印前缀先摘掉，后面所有规则都按「干净的行」来判断
    clean = _strip_junk_prefix(clean)

    tag = _COLLECT_TAG_RE.match(clean)
    if tag:
        rest = clean[tag.end() :].strip()
        if tag.group("tag").lower() in ("image", "img", "pic") or not rest:
            return None
        clean = rest

    # 「【会长选举篇】 第七百四十一期 开始」——方括号里是分卷/篇章标签，标题在后面
    label = re.match(r"^(?P<tag>[【\[][^【】\[\]]{1,12}[】\]])\s*(?=第)", clean)
    if label and re.search(r"[\u4e00-\u9fff]", label.group("tag")):
        clean = clean[label.end() :].strip()

    # [卷名] 第一卷：...
    match = _VOL_TAG_RE.match(clean)
    if match:
        title = _tidy(match.group("title"))
        if title and not any(word in title for word in _META_TITLE_WORDS):
            return _candidate(line_no, raw, clean, title, 1, 0.97, "volume", "volume_tag")
        return _candidate(line_no, raw, clean, title or clean, 1, 0.0, "volume", "meta_volume")

    # 【第一卷】 / 【第二卷  会长线】 / 【第2.5卷 番外篇】——方括号包起来的卷标记
    match = _BRACKET_VOL_RE.match(clean)
    if match:
        inner = re.sub(r"[\s\u3000]+", " ", match.group("inner")).strip()
        return _candidate(line_no, raw, clean, inner, 1, 0.97, "volume", "bracket_volume")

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
        # 「第一卷 : 第七十三章 标题」——卷号只是整理者加的前缀，真正要的是章节
        inner = _CHAP_RE.match(title) if title else None
        inner_number: int | None = None
        inner_title = ""
        has_sep = False
        display = title
        if inner:
            rest = inner.group("rest")
            has_sep = bool(re.match(r"^[\s:：、.．\-—]+", rest))
            inner_title = _tidy(rest)
            inner_number = cn_to_int(inner.group("num"))
        elif title:
            # 反爬水印常常塞在卷号前缀后面：「第一卷 : I铃医⒎4无咎 第九十一章 …」，
            # 章号被推到行中，前缀再短也不像正文，把章号后面的部分当标题。
            buried = _BURIED_CHAP_RE.search(title)
            if buried and buried.start() <= 30 and "。" not in title[: buried.start()]:
                has_sep = True
                display = title[buried.start() :]
                inner_title = _tidy(title[buried.end() :])
                inner_number = cn_to_int(buried.group("num"))
        if inner_number is not None:
            reject = _looks_like_title_reject(
                inner_title, 40, allow_quotes=has_sep, allow_trailing_period=has_sep
            )
            if reject:
                return _candidate(
                    line_no, raw, clean, display, 2, 0.0, "chapter", reject,
                    inner_number, "chapter",
                )
            return _candidate(
                line_no, raw, clean, display, 2, 0.95 if inner_title else 0.90,
                "chapter", "volume_prefixed_chapter", inner_number, "chapter",
            )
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
        raw_rest = match.group("rest")
        rest = raw_rest.strip()
        has_sep = bool(re.match(r"^[\s:：、.．\-—，,（(]+", raw_rest))
        if any(char in clean for char in "。；;"):
            return _candidate(line_no, raw, clean, clean, 2, 0.0, "special", "sentence_punctuation")
        # 「前言驳回──」这种把标签直接粘在正文上开头的句子不是标题；
        # 「番外一」「番外二」只是用数字续编号，仍然算标题。
        if rest and not has_sep and not re.fullmatch(rf"[{_NUM_CHARS}]+", rest):
            return _candidate(
                line_no, raw, clean, clean, 2, 0.0, "special", "prose_after_label"
            )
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
        if title and _is_meta_block(title):
            return _candidate(
                line_no, raw, clean, clean, 2, 0.50, "meta", "meta_chapter", number, "chapter"
            )
        if unit == "节" and rest and not has_sep:
            return _candidate(
                line_no, raw, clean, title or clean, 2, 0.0, "chapter", "prose_after_unit",
                number, "chapter",
            )
        if not has_sep and title:
            if len(title) > 14 or any(char in title for char in "，。；！？!?"):
                # 有的书正文标题就写成「第1章怎么进了敌人的大本营啊?」，编号和
                # 标题之间没有空格。单独一行看起来和正文无异，先给个低于阈值的
                # 分数，让编号链校验来决定它到底是不是章节。
                return _candidate(
                    line_no, raw, clean, clean, 2, 0.50, "chapter", "prose_after_unit",
                    number, "chapter",
                )
            score = 0.87
        else:
            score = 0.95 if title else 0.90
        reject = _looks_like_title_reject(
            title, 40, allow_quotes=has_sep, allow_trailing_period=has_sep
        )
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
        reject = _looks_like_title_reject(
            title, 40, allow_quotes=True, allow_trailing_period=has_sep
        )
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
        # 「00. 上架感言（安妮）」这类条目虽然带编号，本质是公告/感言
        if any(word in title for word in _META_NUMERIC_WORDS) or title in _META_EXACT:
            return _candidate(
                line_no, raw, clean, title, 2, 0.50, "meta", "meta_numeric",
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

    # 章号被水印搅成乱码：「?·第二百三yi另（七）捌泗企是邬流十章 标题」「三百零六章 标题」
    noisy = _NOISY_CHAP_RE.match(clean)
    if noisy and re.search(r"[一二三四五六七八九十百千零〇两0-9]", noisy.group("head")):
        return _candidate(
            line_no, raw, clean, clean, 2, 0.40, "chapter", "noisy_chapter", None, "chapter"
        )

    # 章号丢了单位：「第286 爱丽和真理奈」「第十四青蛇罗伊」——先按下限记分，
    # 只有和邻居连成递增链（_validate_sequences）才会被提升为章节
    no_unit = _CHAP_NO_UNIT_RE.match(clean)
    if no_unit and re.search(r"[\u3400-\u9fffA-Za-z]", no_unit.group("title")):
        number = cn_to_int(no_unit.group("num"))
        if number:
            return _candidate(
                line_no, raw, clean, clean, 2, 0.50, "chapter", "chapter_no_unit",
                number, "chapter",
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
    if not re.search(r"[\u3400-\u9fff\uf900-\ufaffA-Za-z]", title):
        return "no_cjk"
    if not re.search(r"[\u3400-\u9fff\uf900-\ufaff]", title) and title[0].isdigit():
        # 「9.163CM」这类量句式正文，虽然带编号但不是标题
        return "no_cjk"
    if title[0] in "、.．:：,，;；-—":
        return "starts_with_separator"
    probe = _SPEAKER_TAIL_RE.sub("", title)
    if any(char in probe for char in "%。；;"):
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


def _sequence_looks_numbered(numbers: list[int], minimum: int = 8) -> bool:
    """True when the numbers climb like a chapter index (``1,2,3…``).

    Prose can satisfy the shape by accident (「就在十三转身的同时」), and those
    accidental families carry arbitrary numbers.  Real headings step by one.
    """
    if len(numbers) < minimum or len(set(numbers)) < minimum or max(numbers) < minimum:
        return False
    steps = [later - earlier for earlier, later in zip(numbers, numbers[1:])]
    if not steps:
        return False
    plus_one = sum(1 for step in steps if step == 1) / len(steps)
    return plus_one >= 0.5


def _detect_custom_labels(
    document: Document,
    taken: set[int],
    learned: dict[str, int] | None = None,
) -> list[Candidate]:
    """Pick up heading styles the author invented (``Day.1 神秘压感笔``).

    A one-off line like that looks exactly like prose, so the style can only be
    recognised statistically: the same prefix, followed by a number that keeps
    climbing, repeated on isolated lines many times over the book.

    Families the user already taught (``Profile.labels``) are trusted: they need
    only 3 occurrences and one blank-line neighbour, because the user has
    confirmed the shape by hand.
    """
    learned = learned or {}
    groups: dict[str, list[tuple[int, str, int, str]]] = {}
    for index, line in enumerate(document.lines):
        if line.blank:
            continue
        text = line.text.strip()
        if not text or len(text) > 46:
            continue
        parts = _label_parts(text)
        if parts is None or parts[0] == "第":
            continue
        stem, number, rest = parts
        key = stem.lower()
        is_learned = key in learned
        if is_learned:
            isolated = _blank_line(document, index - 1) or _blank_line(document, index + 1)
        else:
            isolated = _blank_line(document, index - 1) and _blank_line(document, index + 1)
        if not isolated:
            continue
        groups.setdefault(key, []).append((index, text, number, rest))

    found: list[Candidate] = []
    for key, entries in groups.items():
        if key in learned:
            if len(entries) < 3:
                continue
            level = learned[key]
        else:
            if not _sequence_looks_numbered([entry[2] for entry in entries]):
                continue
            level = 2
        for index, text, number, rest in entries:
            if index + 1 in taken:
                continue
            found.append(
                _candidate(
                    index + 1, line_text(document, index), text, text, level, 0.90,
                    "chapter", "custom_label", number, "custom",
                )
            )
    return found


_INDENT_PREFIXES = ("\u3000", "\t", "  ")
_PART_RE = re.compile(r"^[（(]\s*(?P<num>\d{1,3})\s*[）)]$")


def _indented(raw: str) -> bool:
    return raw.startswith(_INDENT_PREFIXES)


def _detect_indented_titles(
    document: Document, taken: set[int], numbered: int = 0, wide: bool = False
) -> list[Candidate]:
    """Unnumbered titles found by paragraph indentation.

    A lot of hand-proofed txt files indent every prose paragraph (``　　…``) and
    leave chapter titles flush left, often with no number at all (「早晨了」).
    Once the whole file is indentation-consistent, "flush left + short + next
    line indented" is a reliable heading signal — no numbering required.
    """
    body = [line for line in document.lines if not line.blank]
    if len(body) < 200:
        return []
    indented = sum(1 for line in body if _indented(line.text))
    if not wide and indented < len(body) * 0.55:
        return []

    picked: list[tuple[int, str, int | None]] = []
    for index, line in enumerate(document.lines):
        if line.blank or _indented(line.text):
            continue
        text = line.text.strip()
        if not text or len(text) > 24 or index + 1 in taken:
            continue
        # 行内带全角空格的是水印乱码，不是标题
        if "\u3000" in text:
            continue
        # 标题行前面得有空行：整本用空行分隔段落的文件才走这条规则，
        # 否则「一句话一段、行首顶格」的对话也会被当成标题
        if not wide and (index == 0 or not document.lines[index - 1].blank):
            continue
        if _BRACKET_VOL_RE.match(text) or _VOL_RE.match(text) or _VOL_PLAIN_RE.match(text):
            continue
        part = _PART_RE.match(text)
        is_bare_number = text.isascii() and text.isdigit() and len(text) <= 4
        if part is None and not is_bare_number:
            if any(char in text for char in _META_TITLE_WORDS + _META_LINE_WORDS):
                continue
            if _looks_like_title_reject(text, max_len=24):
                continue
            if not re.search(r"[\u3400-\u9fffA-Za-z]", text):
                continue
        # 标题后面紧跟（跳过空行后）缩进正文，才说明这一行是标题而不是独句；
        # 宽候选模式不要求排版证据，宁可多收
        if not wide:
            following = index + 1
            while following < len(document.lines) and document.lines[following].blank:
                following += 1
            if following >= len(document.lines) or not _indented(document.lines[following].text):
                continue
        number = int(text) if is_bare_number else None
        picked.append((index, text, number))

    # 裸数字（「1」「2」…）只有在全书构成一条 1,2,3… 的编号链时才可信
    bare = [number for _, _, number in picked if number is not None]
    if bare and (len(bare) < 3 or not _sequence_looks_numbered(bare, minimum=3)):
        picked = [item for item in picked if item[2] is None]
    fresh = [item for item in picked if item[0] + 1 not in taken]
    if len(fresh) < (3 if wide else 8):
        return []
    # 已经有成型的编号章节链时，顶格的短行多半是对话或公告，不再补结构标题
    if not wide and numbered >= 30 and len(fresh) < numbered * 0.2:
        return []

    found: list[Candidate] = []
    parent = ""
    for index, text, number in fresh:
        if number is not None:
            found.append(
                _candidate(
                    index + 1, line_text(document, index), text, text, 2, 0.80,
                    "chapter", "bare_number", number, "arabic",
                )
            )
            parent = ""
            continue
        part = _PART_RE.match(text)
        if part is not None and parent:
            text = f"{parent}（{part.group('num')}）"
        else:
            parent = re.sub(r"[（(]\s*\d{1,3}\s*[）)]$", "", text).strip()
        found.append(
            _candidate(
                index + 1, line_text(document, index), text, text, 2, 0.84,
                "chapter", "indented_title", None, "struct",
            )
        )
    return found


def suggest_labels(
    document: Document,
    candidates: list[Candidate],
    minimum: int = 4,
    limit: int = 10,
) -> list[tuple[str, int, str]]:
    """Report repeated "prefix + number" shapes that were *not* recognised.

    This is the teaching aid behind ``noveltoc inspect --suggest``: when a book
    comes out nearly empty, the families listed here are the ones the user can
    confirm by hand (then ``learn`` turns them into profile label rules).
    """
    accepted = {candidate.line_no for candidate in candidates if candidate.score >= 0.6}
    counts: dict[str, list[tuple[int, str]]] = {}
    for index, line in enumerate(document.lines):
        if line.blank or index + 1 in accepted:
            continue
        text = line.text.strip()
        if not text or len(text) > 46:
            continue
        parts = _label_parts(text)
        if parts is None or parts[0] == "第":
            continue
        if not (_blank_line(document, index - 1) and _blank_line(document, index + 1)):
            continue
        counts.setdefault(parts[0], []).append((index + 1, parts[1], text))
    suggestions = [
        (stem, len(items), items[0][2])
        for stem, items in counts.items()
        if len(items) >= minimum
        and _sequence_looks_numbered([item[1] for item in items], minimum)
    ]
    suggestions.sort(key=lambda item: item[1], reverse=True)
    return suggestions[:limit]



def line_text(document: Document, index: int) -> str:
    return document.lines[index].text


_VOLUME_META_WORDS = (
    "悬赏", "月票", "加更", "抽奖", "抽卡", "更新", "公示", "请假", "公告",
    "感言", "通知", "新群", "书群", "求票", "上榜", "双更", "爆更", "福利",
    "刷新", "没了",
)

# 文件头/版权块的行，长得再像标题也不是章节
_META_LINE_WORDS = ("作者", "简介", "来源", "版权", "首发", "声明", "本书名称")


_VOLUME_PREFIX_RE = re.compile(r"^\s*(第[0-9〇零一二三四五六七八九十百千万两]+[卷部篇集])\s*[:：]")


def _demote_prefixed_announcements(candidates: list[Candidate]) -> None:
    """Drop volume-shaped lines that reuse a chapter's own volume prefix.

    In ``第一卷 : 第七十三章 …`` style files the compiler repeats the volume
    header on every line; announcements written the same way must not turn into
    volumes of their own, otherwise one book ends up with a dozen "第一卷".
    """
    prefixes = set()
    for candidate in candidates:
        if candidate.reason not in ("volume_prefixed_chapter", "chapter"):
            continue
        match = _VOLUME_PREFIX_RE.match(candidate.raw)
        if match:
            prefixes.add(match.group(1))
    if not prefixes:
        return
    for candidate in candidates:
        if candidate.level != 1 or candidate.kind != "volume" or candidate.score < 0.6:
            continue
        match = _VOLUME_PREFIX_RE.match(candidate.raw)
        if not match or match.group(1) not in prefixes:
            continue
        if not any(word in candidate.title for word in _VOLUME_META_WORDS):
            continue
        candidate.score = min(candidate.score, 0.40)
        candidate.reason = "prefixed_announcement"


def _demote_repeated_volumes(candidates: list[Candidate]) -> None:
    """Demote volume lines that point at a volume already opened.

    Some compilations prefix every line with the volume header
    (``第一卷 : 【悬赏】开个无上限悬赏~``), which turns announcements into
    phantom volumes.  A real volume boundary either advances the counter or
    carries a genuine arc name, so two patterns get demoted: the same number
    as the current volume, and a stale number whose title is an announcement.
    """
    highest = 0
    for candidate in sorted(candidates, key=lambda item: item.line_no):
        if candidate.level != 1 or candidate.kind != "volume" or candidate.score < 0.6:
            continue
        number = candidate.number
        if number is None:
            continue
        if number <= highest and any(
            word in candidate.title for word in _VOLUME_META_WORDS
        ):
            candidate.score = min(candidate.score, 0.40)
            candidate.reason = "repeated_volume"
            continue
        highest = max(highest, number)


def _validate_sequences(candidates: list[Candidate], demote_dense: bool = False) -> None:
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
        for family in ("chapter", "arabic", "cnlist", "custom"):
            items = [
                candidate
                for candidate in segment
                if candidate.family == family
                and candidate.kind != "meta"
                and candidate.number is not None
                and candidate.score >= 0.5
            ]
            if not items:
                continue
            runs: list[list[Candidate]] = []
            current_run: list[Candidate] = [items[0]]
            for previous, item in itertools.pairwise(items):
                if (
                    item.number is not None
                    and previous.number is not None
                    and 1 <= item.number - previous.number <= 3
                ):
                    current_run.append(item)
                else:
                    runs.append(current_run)
                    current_run = [item]
            runs.append(current_run)

            for run in runs:
                if len(run) < 3:
                    continue
                # 行距一直 <=2 的递增编号串通常就是正文或目录里的列表；但整本
                # 书都用紧凑格式（章节之间不空行）时就该照常认定为章节链。
                dense = all(
                    b.line_no - a.line_no <= 2 for a, b in itertools.pairwise(run)
                )
                if dense and demote_dense:
                    for candidate in run:
                        candidate.score = min(candidate.score, 0.40)
                        if candidate.reason != "meta_volume":
                            candidate.reason = "unordered_list"
                else:
                    for candidate in run:
                        candidate.score = max(candidate.score, 0.95)


_CN_RENDER_DIGITS = "零一二三四五六七八九"
_CN_RENDER_UNITS = ("千", "百", "十", "")


def int_to_cn(value: int) -> str:
    """Render a small integer in the Chinese numeral style authors use."""
    if value <= 0:
        return "零"
    if value < 10:
        return _CN_RENDER_DIGITS[value]
    chunks: list[str] = []
    started = False
    pending_zero = False
    digits = (value // 1000 % 10, value // 100 % 10, value // 10 % 10, value % 10)
    for digit, unit in zip(digits, _CN_RENDER_UNITS):
        if digit == 0:
            pending_zero = started
            continue
        if pending_zero:
            chunks.append("零")
            pending_zero = False
        chunks.append(_CN_RENDER_DIGITS[digit] + unit)
        started = True
    text = "".join(chunks)
    return text[1:] if text.startswith("一十") else text


def _fill_number_gaps(candidates: list[Candidate]) -> None:
    """Give a noisy chapter line the number its neighbours imply.

    Scraped files wreck the numeral itself (``第二百三yi另…十章``), so the line
    cannot be parsed on its own.  When it sits between chapters n-1 and n+1,
    the only number it can be is n, and the title is rewritten accordingly.
    """
    accepted = [
        candidate
        for candidate in sorted(candidates, key=lambda item: item.line_no)
        if candidate.level == 2
        and candidate.kind == "chapter"
        and candidate.number is not None
        and candidate.score >= 0.6
    ]
    for candidate in candidates:
        if candidate.reason != "noisy_chapter" or candidate.score < 0.4:
            continue
        before = [item for item in accepted if item.line_no < candidate.line_no]
        after = [item for item in accepted if item.line_no > candidate.line_no]
        if not before or not after:
            continue
        prev_item = before[-1]
        next_item = after[0]
        if prev_item.number is None or next_item.number is None:
            continue
        if next_item.number - prev_item.number != 2:
            continue
        number = prev_item.number + 1
        unit = re.search(r"[章节節幕期]", candidate.clean)
        unit_char = unit.group(0) if unit else "章"
        rest = candidate.clean.split(unit_char, 1)[-1].lstrip(" :：、.")
        candidate.number = number
        candidate.score = 0.90
        candidate.reason = "repaired_chapter"
        numeral = int_to_cn(number) if not re.match(r"^第?\d", prev_item.title) else str(number)
        candidate.title = f"第{numeral}{unit_char} {rest}".strip()


def _drop_duplicate_headings(candidates: list[Candidate]) -> None:
    """Drop a heading that repeats the one right above it.

    Scraped files sometimes contain the same chapter twice: once wrapped in a
    marker (``【加更】第13章：…``) or with a promo tail (``第55章：邪神降临（日更…）``)
    and once bare.  Only neighbours are compared; chapters that restart
    numbering far apart are left alone.
    """
    previous: Candidate | None = None
    for candidate in sorted(candidates, key=lambda item: item.line_no):
        if candidate.score < 0.6 or candidate.kind not in ("chapter", "volume"):
            continue
        if previous is not None and candidate.line_no - previous.line_no <= 3:
            same_number = (
                candidate.number is not None
                and candidate.number == previous.number
                and candidate.family == previous.family
            )
            shorter, longer = sorted((previous.title, candidate.title), key=len)
            repeated = previous.title == candidate.title or (
                same_number and longer.startswith(shorter)
            )
            if repeated:
                noisy_prev = any(char in previous.title for char in "【（(")
                noisy_cur = any(char in candidate.title for char in "【（(")
                if noisy_prev and not noisy_cur:
                    previous.score = 0.40
                    previous.reason = "duplicate_heading"
                else:
                    candidate.score = 0.40
                    candidate.reason = "duplicate_heading"
                previous = candidate
                continue
        previous = candidate


def _blank_line(doc: Document, index: int) -> bool:
    return 0 <= index < len(doc.lines) and doc.lines[index].blank


def _uses_blank_separation(doc: Document, candidates: list[Candidate]) -> bool:
    """Return True when the file consistently puts a blank line before headings.

    Files exported from most sites insert an empty line before each chapter
    title.  When that holds, "no blank line around it" becomes a usable signal
    for prose-embedded lists; when it does not, the signal is meaningless and
    must not be used.
    """
    total = with_blank = 0
    for candidate in candidates:
        # 只看「第X章」「第X卷」这类本身就可靠的标题，纯数字编号先排除在外，
        # 否则正文列表被抬成候选后会把比例拉低，形成循环论证。
        if candidate.family not in ("chapter", "volume"):
            continue
        if candidate.score < 0.6:
            continue
        if candidate.line_no < 2:
            continue
        total += 1
        if _blank_line(doc, candidate.line_no - 2):
            with_blank += 1
    return total >= 1 and with_blank / total >= 0.7


def _drop_inline_lists(doc: Document, candidates: list[Candidate]) -> None:
    """Demote ordered lists that sit inside a paragraph.

    Lists such as ``1.初级宠物调教`` .. ``6.初级刻印术`` are packed one line
    apart, open right after a prose line and end right before the next prose
    line, whereas real headings keep a blank line around them.  Only applied
    when the document itself uses blank-line separation.
    """
    if not _uses_blank_separation(doc, candidates):
        return

    blocks: list[list[Candidate]] = []
    for candidate in sorted(candidates, key=lambda item: item.line_no):
        if not candidate.accepted:
            continue
        if blocks:
            previous = blocks[-1][-1]
            gap = candidate.line_no - previous.line_no
            between = range(previous.line_no, candidate.line_no - 1)
            contiguous = gap <= 2 and not any(doc.lines[i].blank for i in between)
            if contiguous:
                blocks[-1].append(candidate)
                continue
        blocks.append([candidate])

    for block in blocks:
        if len(block) < 2:
            continue
        first, last = block[0], block[-1]
        if first.line_no < 2 or last.line_no >= len(doc.lines):
            continue
        if doc.lines[first.line_no - 2].blank or doc.lines[last.line_no].blank:
            continue
        for candidate in block:
            candidate.score = min(candidate.score, 0.40)
            if candidate.reason != "meta_volume":
                candidate.reason = "inline_list"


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


_SEP_SPLIT_RE = re.compile(r"^={6,}\s*$")


def _detect_separator_chapters(
    doc: Document, existing: set[int], live: int, min_separators: int = 3
) -> list[Candidate]:
    """Split chapters at ``===`` separator lines when separators dominate.

    Some novels divide chapters with bare separator lines; the title (when
    present) is the first short line after the separator.  Kicks in when the
    file is full of separators and they clearly outnumber detected headings —
    half-detected books (titled separators + bare separators) included.
    """
    separators = [
        index
        for index, line in enumerate(doc.lines)
        if _SEP_SPLIT_RE.match(line.text.strip())
    ]
    if len(separators) < min_separators or live > len(separators):
        return []
    out: list[Candidate] = []
    number = 0
    for index in separators:
        line_no = index + 1
        # 分割线后第一段非空内容：短行当作标题，长行说明该章无标题
        title: str | None = None
        title_index = index
        for offset in (1, 2):
            candidate_index = index + offset
            if candidate_index >= len(doc.lines):
                break
            text = doc.lines[candidate_index].text.strip()
            if not text:
                continue
            if len(text) <= 30 and not any(c in text for c in "。！？；…") and not text.isdigit():
                title = text
                title_index = candidate_index
                line_no = candidate_index + 1
            break
        if title and title_index + 1 in existing:
            continue  # 这个标题行已经有检测结果，不重复收录
        number += 1
        title = title or f"第{int_to_cn(number)}章"
        out.append(
            _candidate(line_no, doc.lines[line_no - 1].text, title, title, 2, 0.85,
                       "chapter", "separator")
        )
    return out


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

    custom = _detect_custom_labels(
        document,
        {candidate.line_no for candidate in candidates},
        options.profile.label_stems() if options.profile else None,
    )
    candidates.extend(custom)
    candidates.extend(
        _detect_separator_chapters(
            document,
            {candidate.line_no for candidate in candidates if candidate.score > 0},
            live=sum(1 for candidate in candidates if candidate.score > 0),
        )
    )
    candidates.extend(
        _detect_indented_titles(
            document,
            {candidate.line_no for candidate in candidates},
            numbered=sum(
                1
                for candidate in candidates
                if candidate.number is not None and candidate.kind == "chapter"
            ),
            wide=options.wide,
        )
    )
    _demote_prefixed_announcements(candidates)
    _demote_repeated_volumes(candidates)
    _validate_sequences(candidates)
    _drop_inline_lists(document, candidates)
    # 列表被降级后，被它拦腰截断的真实章节链需要重新接起来；这一遍在确认
    # 文件本身用空行分隔标题时，才会把贴得很密的编号串当成列表压下去。
    _validate_sequences(
        candidates, demote_dense=_uses_blank_separation(document, candidates)
    )
    _fill_number_gaps(candidates)
    _drop_duplicate_headings(candidates)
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
