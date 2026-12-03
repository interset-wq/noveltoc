"""Benchmark: score parsed TOC output against golden, and simulate edits."""

from __future__ import annotations

import re
from collections import Counter


def normalize_title(title: str) -> str:
    """Canonical form for comparison: halfwidth, no whitespace, lowercased."""
    table = str.maketrans("０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ：（）", "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz:()")
    normalized = title.translate(table)
    return re.sub(r"\s+", "", normalized).lower()


def score(parsed: list[dict], golden: dict) -> dict:
    """Compare parsed headings against golden by (line, normalized title).

    Level mismatches count separately and do not affect P/R/F1.
    """
    golden_keys = {
        (h["line"], normalize_title(h["title"])): h.get("level", 2)
        for h in golden["headings"]
    }
    parsed_keys = [
        (h["line"], normalize_title(h["title"]), h.get("level", 2))
        for h in parsed
    ]
    tp = fp = 0
    level_errors = 0
    for line, ntitle, level in parsed_keys:
        expected = golden_keys.get((line, ntitle))
        if expected is None:
            fp += 1
        else:
            tp += 1
            if expected != level:
                level_errors += 1
    fn = len(golden_keys) - tp
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / len(golden_keys) if golden_keys else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "level_errors": level_errors,
    }


def simulate_edits(parsed: list[dict], golden: dict, min_pattern: int = 3) -> dict:
    """Simulate the human edit loop on path B.

    False positives sharing a reason prefix (>= *min_pattern* of them) are one
    pattern-level drop; the rest are line-level drops.  Each round submits all
    currently affordable edits (all pattern groups + all lone lines), matching
    "every drop helps the machine".
    """
    golden_keys = {
        (h["line"], normalize_title(h["title"])) for h in golden["headings"]
    }
    fps = [h for h in parsed if (h["line"], normalize_title(h["title"])) not in golden_keys]
    missed = len(golden_keys) - len(golden_keys & {(h["line"], normalize_title(h["title"])) for h in parsed})
    groups: Counter[str] = Counter(
        h.get("reason", "unknown").split("-")[0] for h in fps
    )
    pattern_edits = 0
    lone = 0
    for h in fps:
        stem = h.get("reason", "unknown").split("-")[0]
        if groups[stem] >= min_pattern:
            continue
        lone += 1
    pattern_edits = sum(1 for c in groups.values() if c >= min_pattern)
    edits = pattern_edits + lone
    rounds = 1 if edits else 0
    return {
        "edits": edits,
        "rounds": rounds,
        "missed": missed,
        "fp": len(fps),
        "pattern_groups": pattern_edits,
    }
