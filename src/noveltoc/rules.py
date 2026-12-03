"""Load heading-detection rules from the package-level rules.json.

The JSON is the single source of truth for the label shapes the detector
recognises (第X章 / 卷X / 1、标题 …), mirroring legado's ``txtTocRule.json``
approach: one rule per title shape, each with an ``enable`` switch so coverage
can be audited and tweaked without touching code.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

_RULES_PATH = Path(__file__).parent / "rules.json"


@dataclass(slots=True)
class HeadingRule:
    id: str
    name: str
    enable: bool
    level: int
    kind: str
    example: str
    pattern: re.Pattern[str]


_cache: dict[str, HeadingRule] | None = None
_num_class: str | None = None


def num_class() -> str:
    """The character class covering Arabic and Chinese numerals."""
    load_rules()
    return _num_class or ""


def load_rules() -> dict[str, HeadingRule]:
    """Return all rules from ``rules.json`` keyed by id (cached per process)."""
    global _cache, _num_class
    if _cache is None:
        data = json.loads(_RULES_PATH.read_text(encoding="utf-8"))
        num_class: str = data["num_class"]
        _num_class = num_class
        rules: dict[str, HeadingRule] = {}
        for item in data["rules"]:
            pattern = item["regex"].replace("{num}", f"[{num_class}]+")
            rules[item["id"]] = HeadingRule(
                id=item["id"],
                name=item.get("name", item["id"]),
                enable=bool(item.get("enable", True)),
                level=int(item.get("level", 2)),
                kind=str(item.get("kind", "chapter")),
                example=str(item.get("example", "")),
                pattern=re.compile(pattern),
            )
        _cache = rules
    return _cache


def rule(rule_id: str) -> HeadingRule:
    return load_rules()[rule_id]
