from __future__ import annotations

import unittest

from noveltoc.bench import normalize_title, score, simulate_edits


class NormalizeTitleTests(unittest.TestCase):
    def test_fullwidth_space_case_insensitive(self):
        self.assertEqual(normalize_title("第１章 　测试"), normalize_title("第1章 测试"))
        self.assertEqual(normalize_title("ABC"), normalize_title("abc"))

    def test_different_titles_differ(self):
        self.assertNotEqual(normalize_title("第一章 甲"), normalize_title("第一章 乙"))


class ScoreTests(unittest.TestCase):
    def test_perfect_match(self):
        golden = {"headings": [
            {"line": 1, "title": "第一章 甲", "level": 2},
            {"line": 5, "title": "第二章 乙", "level": 2},
        ]}
        parsed = [
            {"line": 1, "title": "第一章 甲", "level": 2},
            {"line": 5, "title": "第二章 乙", "level": 2},
        ]
        s = score(parsed, golden)
        self.assertEqual(s["tp"], 2)
        self.assertAlmostEqual(s["recall"], 1.0)
        self.assertAlmostEqual(s["precision"], 1.0)
        self.assertEqual(s["level_errors"], 0)

    def test_wrong_line_not_matched(self):
        golden = {"headings": [{"line": 1, "title": "第一章 甲", "level": 2}]}
        parsed = [{"line": 2, "title": "第一章 甲", "level": 2}]
        s = score(parsed, golden)
        self.assertEqual(s["tp"], 0)
        self.assertEqual(s["fp"], 1)
        self.assertEqual(s["fn"], 1)

    def test_level_error_counted_separately(self):
        golden = {"headings": [{"line": 1, "title": "第一章 甲", "level": 1}]}
        parsed = [{"line": 1, "title": "第一章 甲", "level": 2}]
        s = score(parsed, golden)
        self.assertEqual(s["tp"], 1)
        self.assertEqual(s["level_errors"], 1)


class SimulateEditsTests(unittest.TestCase):
    def test_pattern_group_counts_once(self):
        golden = {"headings": [{"line": 1, "title": "真章", "level": 2}]}
        parsed = [
            {"line": 1, "title": "真章", "level": 2},
            {"line": 10, "title": "列表 甲", "level": 2, "reason": "pattern-list"},
            {"line": 20, "title": "列表 乙", "level": 2, "reason": "pattern-list"},
            {"line": 30, "title": "列表 丙", "level": 2, "reason": "pattern-list"},
            {"line": 40, "title": "噪声 行", "level": 2, "reason": "noise-x"},
        ]
        r = simulate_edits(parsed, golden)
        self.assertEqual(r["edits"], 2)  # 1 次形态级 drop（3 个同类）+ 1 次行级 drop
        self.assertEqual(r["rounds"], 1)

    def test_no_errors_zero_edits(self):
        golden = {"headings": [{"line": 1, "title": "第一章 甲", "level": 2}]}
        parsed = [{"line": 1, "title": "第一章 甲", "level": 2}]
        self.assertEqual(simulate_edits(parsed, golden)["edits"], 0)


if __name__ == "__main__":
    unittest.main()
