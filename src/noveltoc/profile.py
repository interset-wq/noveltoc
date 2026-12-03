"""Learned profiles produced from a human-corrected index."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class PatternRule:
    regex: str
    level: int = 2
    score: float = 0.82
    kind: str = "chapter"

    def compile(self) -> re.Pattern[str] | None:
        try:
            return re.compile(self.regex)
        except re.error:
            return None

    def to_dict(self) -> dict:
        return {
            "regex": self.regex,
            "level": self.level,
            "score": self.score,
            "kind": self.kind,
        }


@dataclass(slots=True)
class LabelRule:
    """A heading style the user confirmed by hand: ``Day.1 标题`` → stem ``Day``."""

    stem: str
    level: int = 2

    def to_dict(self) -> dict:
        return {"stem": self.stem, "level": self.level}

    @classmethod
    def from_dict(cls, data: dict) -> LabelRule:
        return cls(stem=str(data["stem"]), level=int(data.get("level", 2)))


@dataclass(slots=True)
class Profile:
    patterns: list[PatternRule] = field(default_factory=list)
    labels: list[LabelRule] = field(default_factory=list)
    blacklist: list[str] = field(default_factory=list)
    title_len: tuple[int, int] | None = None
    volume_keywords: list[str] = field(default_factory=list)

    def label_stems(self) -> dict[str, int]:
        return {rule.stem.lower(): rule.level for rule in self.labels}

    def to_dict(self) -> dict:
        data: dict = {
            "patterns": [rule.to_dict() for rule in self.patterns],
            "labels": [rule.to_dict() for rule in self.labels],
            "blacklist": list(self.blacklist),
            "volume_keywords": list(self.volume_keywords),
        }
        if self.title_len:
            data["title_len"] = list(self.title_len)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> Profile:
        raw_len = data.get("title_len")
        title_len = None
        if isinstance(raw_len, (list, tuple)) and len(raw_len) == 2:
            title_len = (int(raw_len[0]), int(raw_len[1]))
        return cls(
            patterns=[
                PatternRule(
                    regex=str(item["regex"]),
                    level=int(item.get("level", 2)),
                    score=float(item.get("score", 0.82)),
                    kind=str(item.get("kind", "chapter")),
                )
                for item in data.get("patterns", [])
                if item.get("regex")
            ],
            labels=[
                LabelRule.from_dict(item)
                for item in data.get("labels", [])
                if item.get("stem")
            ],
            blacklist=[str(item) for item in data.get("blacklist", [])],
            title_len=title_len,
            volume_keywords=[str(item) for item in data.get("volume_keywords", [])],
        )


def load_profile(path: str | Path | None) -> Profile | None:
    if not path:
        return None
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"profile not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"{path}: profile must be a JSON object")
    profile = Profile.from_dict(data)
    profile.patterns = [rule for rule in profile.patterns if rule.compile() is not None]
    return profile


def save_profile(profile: Profile, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(profile.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path
