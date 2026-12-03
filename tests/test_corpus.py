from __future__ import annotations

import unittest

from noveltoc.corpus import strip_gutenberg_license


class StripGutenbergLicenseTests(unittest.TestCase):
    def test_strips_license_head_and_tail(self):
        text = (
            "The Project Gutenberg eBook of 红楼梦\n"
            "This ebook is for the use of anyone anywhere.\n"
            "\n"
            "*** START OF THE PROJECT GUTENBERG EBOOK 红楼梦 ***\n"
            "\n"
            "第一回 甄士隐梦幻识通灵\n"
            "正文内容。\n"
            "\n"
            "*** END OF THE PROJECT GUTENBERG EBOOK 红楼梦 ***\n"
            "*** START: FULL LICENSE ***\n"
            "License text here.\n"
        )
        body, offset = strip_gutenberg_license(text)
        self.assertTrue(body.startswith("第一回"))
        self.assertTrue(body.rstrip().endswith("正文内容。"))
        self.assertNotIn("License text", body)
        # 正文之前共 5 行（含 START 标记与其后的空行）
        self.assertEqual(offset, 5)

    def test_plain_text_unchanged(self):
        text = "第一回 开篇\n正文\n"
        body, offset = strip_gutenberg_license(text)
        self.assertEqual(body, text)
        self.assertEqual(offset, 0)

    def test_strips_bom(self):
        text = "﻿第一回 开篇\n"
        body, offset = strip_gutenberg_license(text)
        self.assertFalse(body.startswith("﻿"))
        self.assertEqual(offset, 0)


    def test_strips_language_line_when_no_markers(self):
        text = "Language: Chinese\n\n\n\n\n第一回 开篇\n正文\n"
        body, offset = strip_gutenberg_license(text)
        self.assertTrue(body.startswith("第一回"))
        self.assertEqual(offset, 5)

    def test_strips_language_line_after_start_marker(self):
        text = (
            "*** START OF THE PROJECT GUTENBERG EBOOK 西游记 ***\n"
            "Language: Chinese\n"
            "\n"
            "\n"
            "\n"
            "\n"
            "第一回 开篇\n"
            "正文\n"
        )
        body, offset = strip_gutenberg_license(text)
        self.assertTrue(body.startswith("第一回"))
        self.assertEqual(offset, 6)


if __name__ == "__main__":
    unittest.main()
