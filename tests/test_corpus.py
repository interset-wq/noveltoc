from __future__ import annotations

import random
import unittest

from noveltoc.corpus import (
    assemble_novel,
    chapter_stats,
    epub_toc,
    paragraph_fragments,
    sample_ads,
    strip_gutenberg_license,
)
from noveltoc.detect import DetectOptions, detect
from noveltoc.reader import read_document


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


class FragmentTests(unittest.TestCase):
    def test_paragraphs_drop_headings(self):
        text = (
            "第一回 开篇\n"
            "段落一的内容。\n"
            "段落一的第二行。\n"
            "\n"
            "第二回 继续\n"
            "段落二的内容。\n"
            "\n"
            "段落三的内容，前面没有标题。\n"
        )
        frags = paragraph_fragments(text)
        joined = "".join(f["text"] for f in frags)
        self.assertNotIn("第一回", joined)
        self.assertNotIn("第二回", joined)
        self.assertIn("段落一的内容。", joined)
        self.assertIn("段落三的内容", joined)
        # 段落粒度：三个段落 → 三个碎片
        self.assertEqual(len(frags), 3)
        self.assertEqual([f["no"] for f in frags], [0, 1, 2])

    def test_detect_heading_lines_can_be_passed_explicitly(self):
        text = "自创体系第一节\n段落内容。\n"
        frags = paragraph_fragments(text, heading_lines={1})
        self.assertEqual(len(frags), 1)
        self.assertEqual(frags[0]["text"], "段落内容。\n")


class ChapterStatsTests(unittest.TestCase):
    def test_head_tail_middle(self):
        import tempfile
        from pathlib import Path

        text = (
            "第一章 开头\n" + "字" * 100 + "\n"
            "第二章 中间\n" + "字" * 500 + "\n"
            "第三章 结尾\n" + "字" * 200 + "\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "book.txt"
            path.write_text(text, encoding="utf-8")
            doc = read_document(path)
            result = detect(doc, DetectOptions())
            stats = chapter_stats(doc, result)
        self.assertEqual(stats["chapters"], 3)
        self.assertEqual(stats["head"], 100)
        self.assertEqual(stats["tail"], 200)
        self.assertEqual(stats["middle"]["count"], 1)
        self.assertEqual(stats["middle"]["mean"], 500)
        # 段落长度统计（head/tail 采样）
        para = stats["paragraph"]
        self.assertGreater(para["count"], 0)
        self.assertLessEqual(para["max"], para["min"] + 10_000)
        self.assertGreater(para["mean"], 0)


class AdTests(unittest.TestCase):
    def test_sample_ads_reproducible_and_formatted(self):
        ads1 = sample_ads(random.Random(9), 5)
        ads2 = sample_ads(random.Random(9), 5)
        self.assertEqual(ads1, ads2)
        self.assertEqual(len(ads1), 5)
        for ad in ads1:
            self.assertTrue(any(k in ad for k in ("【", "http", "整理", "完本", "访问")))

    def test_wrapped_paragraphs_unwrapped(self):
        text = (
            "第一回 开篇\n"
            "硬换行段落的第一行，\n"
            "硬换行段落的第二行。\n"
            "\n"
            "第二段独占一行。\n"
        )
        frags = paragraph_fragments(text)
        self.assertEqual(len(frags), 2)
        self.assertEqual(frags[0]["text"], "硬换行段落的第一行，硬换行段落的第二行。\n")
        self.assertEqual(frags[1]["text"], "第二段独占一行。\n")


class AssembleTests(unittest.TestCase):
    POOL = [
        {"no": 0, "text": "甲池段落一。\n"},
        {"no": 1, "text": "甲池段落二。\n"},
        {"no": 2, "text": "甲池段落三。\n"},
    ]

    def TOC(self):
        return {
            "title": "虚拟书",
            "seed": 42,
            "chapters": [
                {"title": "第一章 开端", "level": 2},
                {"title": "第二章 转折", "level": 2},
            ],
        }

    def test_assemble_titles_and_golden(self):
        text, golden = assemble_novel(self.TOC(), [self.POOL])
        lines = text.splitlines()
        self.assertEqual(lines[0], "虚拟书")
        self.assertIn("第一章 开端", text)
        self.assertIn("第二章 转折", text)
        self.assertEqual(len(golden["headings"]), 2)
        self.assertEqual(golden["headings"][0]["line"], 2)
        self.assertEqual(golden["headings"][0]["title"], "第一章 开端")
        # 每章一个碎片：第二章标题行在第一章正文之后
        self.assertLess(golden["headings"][0]["line"], golden["headings"][1]["line"])

    def test_assemble_reproducible(self):
        self.assertEqual(
            assemble_novel(self.TOC(), [self.POOL]),
            assemble_novel(self.TOC(), [self.POOL]),
        )

    def test_ads_injected_but_not_in_golden(self):
        toc = self.TOC()
        toc["ads"] = {"every": 1}
        text, golden = assemble_novel(toc, [self.POOL])
        self.assertTrue(any("整理" in l or "http" in l or "【" in l for l in text.splitlines()))
        self.assertEqual(len(golden["headings"]), 2)

    def test_volume_level(self):
        toc = self.TOC()
        toc["chapters"] = [
            {"title": "第一卷", "level": 1},
            {"title": "第一章 开端", "level": 2},
        ]
        text, golden = assemble_novel(toc, [self.POOL])
        self.assertEqual(golden["headings"][0]["level"], 1)


class EpubTocTests(unittest.TestCase):
    def test_extract_ncx_toc(self):
        import io
        import zipfile

        ncx = """<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head/><docTitle><text>测试之书</text></docTitle><navMap>
    <navPoint id="n1" playOrder="1"><navLabel><text>第一卷</text></navLabel>
      <content src="s1.xhtml"/>
      <navPoint id="n2" playOrder="2"><navLabel><text>第一章 开端</text></navLabel>
        <content src="s2.xhtml"/></navPoint>
      <navPoint id="n3" playOrder="3"><navLabel><text>第二章 转折</text></navLabel>
        <content src="s3.xhtml"/></navPoint>
    </navPoint>
  </navMap></ncx>
"""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("OEBPS/toc.ncx", ncx)
        buf.seek(0)
        toc = epub_toc(buf)
        self.assertEqual(toc["title"], "测试之书")
        self.assertEqual(
            [(c["title"], c["level"]) for c in toc["chapters"]],
            [("第一卷", 1), ("第一章 开端", 2), ("第二章 转折", 2)],
        )


    def test_flat_ncx_levels_by_label(self):
        import io
        import zipfile

        ncx = """<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head/><docTitle><text>扁平书</text></docTitle><navMap>
    <navPoint id="a"><navLabel><text>第一章 甲</text></navLabel><content src="a.xhtml"/></navPoint>
    <navPoint id="b"><navLabel><text>第二章 乙</text></navLabel><content src="b.xhtml"/></navPoint>
  </navMap></ncx>
"""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("toc.ncx", ncx)
        buf.seek(0)
        toc = epub_toc(buf)
        self.assertEqual([c["level"] for c in toc["chapters"]], [2, 2])


    def test_latin_wrapped_paragraphs_keep_spaces(self):
        text = (
            "Chapter 1\n"
            "the quick\n"
            "brown fox jumps.\n"
            "\n"
            "Next paragraph.\n"
        )
        frags = paragraph_fragments(text)
        self.assertEqual(frags[0]["text"], "the quick brown fox jumps.\n")


    def test_ncx_without_navmap_no_crash(self):
        import io
        import zipfile

        ncx = """<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head/><docTitle><text>坏书</text></docTitle></ncx>
"""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("toc.ncx", ncx)
        buf.seek(0)
        toc = epub_toc(buf)
        self.assertEqual(toc["chapters"], [])


    def test_meta_mode_generates_chapters(self):
        toc = {
            "title": "元书",
            "seed": 7,
            "chapters": 4,
            "chapter": {"mean": 300, "min": 100, "max": 600},
            "toc_titles": ["第一章 甲", "第二章 乙", "第三章 丙", "第四章 丁"],
        }
        pool = [{"no": 0, "text": "甲池段落一。"}, {"no": 1, "text": "甲池段落二。"}]
        text, golden = assemble_novel(toc, [pool])
        self.assertEqual(len(golden["headings"]), 4)
        self.assertEqual(golden["headings"][0]["line"], 2)
        # 确定性
        self.assertEqual(text, assemble_novel(toc, [pool])[0])
        # 每章至少有一个段落正文
        self.assertGreater(len(text.splitlines()), 8)

    def test_meta_mode_volume_every(self):
        toc = {"title": "卷书", "seed": 3, "chapters": 5, "volume_every": 2,
               "chapter": {"mean": 300, "min": 100, "max": 600}}
        pool = [{"no": 0, "text": "甲池段落一。"}, {"no": 1, "text": "甲池段落二。"}]
        _, golden = assemble_novel(toc, [pool])
        levels = [(h["title"], h["level"]) for h in golden["headings"]]
        self.assertIn(("第一卷", 1), levels)
        self.assertIn(("第二卷", 1), levels)


if __name__ == "__main__":
    unittest.main()
