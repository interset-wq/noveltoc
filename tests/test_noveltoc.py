from __future__ import annotations

import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from noveltoc.detect import DetectOptions, detect, suggest_labels
from noveltoc.export import export_epub, export_html, export_markdown
from noveltoc.indexfile import IndexEntry, apply_index, learn_profile, load_index, write_index
from noveltoc.model import Book
from noveltoc.profile import LabelRule, Profile, load_profile, save_profile
from noveltoc.reader import read_document

ROOT = Path(__file__).resolve().parents[1]
TXT = ROOT / "txt"
TEMP = ROOT / "temp"
TEMP.mkdir(exist_ok=True)

_DOCS = {}


def sample(part: str) -> Path | None:
    matches = [path for path in TXT.glob("*.txt") if part in path.name]
    return matches[0] if matches else None


def document(part: str):
    path = sample(part)
    if path is None:
        raise unittest.SkipTest(f"sample txt not found: {part}")
    if part not in _DOCS:
        _DOCS[part] = read_document(path)
    return _DOCS[part]


def result(part: str, **kwargs):
    return detect(document(part), DetectOptions(**kwargs))


def detect_text(text: str, **kwargs):
    with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
        path = Path(tmp) / "book.txt"
        path.write_text(text, encoding="utf-8")
        return detect(read_document(path), DetectOptions(**kwargs))


class DetectionTests(unittest.TestCase):
    def test_encoding_gb18030(self):
        doc = document("英雄？我早就不当了")
        self.assertTrue(doc.encoding.startswith("gb18030"))
        self.assertIn("英雄", doc.title)

    def test_flat_standard_novel(self):
        res = result("哥哥我是魔法少女")
        self.assertEqual(res.depth, 1)
        self.assertEqual(len(res.headings), 483)
        self.assertEqual(res.headings[0].line_no, 5)
        self.assertTrue(all(heading.level == 2 for heading in res.headings))
        self.assertFalse(any(heading.title == "第二卷总结" for heading in res.headings))

    def test_two_level_standard_novel(self):
        res = result("重生为美少女")
        self.assertEqual(res.depth, 2)
        volumes = [heading for heading in res.headings if heading.level == 1]
        chapters = [heading for heading in res.headings if heading.level == 2]
        self.assertEqual(len(volumes), 7)
        self.assertEqual(volumes[0].title, "第一卷 欠债还……身？")
        self.assertEqual(chapters[0].line_no, 12)
        self.assertEqual(len(chapters), 499)
        self.assertFalse(any(heading.title == "第四节，紧按太阳穴，轮刮眼眶，一~二~三~……哦不，放错碟了，是一压一压哟。" for heading in chapters))

    def test_numeric_chapters_without_chapter_keyword(self):
        res = result("重生异世界")
        self.assertEqual(res.depth, 1)
        self.assertGreater(len(res.headings), 700)
        self.assertEqual(res.headings[0].line_no, 35)
        self.assertEqual(res.headings[0].title, "1：血族少女（一）")
        numbers = []
        for heading in res.headings:
            match = __import__("re").match(r"^(\d+)", heading.title)
            if match:
                numbers.append(int(match.group(1)))
        self.assertIn(1, numbers)
        self.assertIn(80, numbers)
        self.assertFalse(any(heading.title == "世界：异世界" for heading in res.headings))

    def test_numeric_dot_and_volume_tags(self):
        res = result("血族少女爱上我")
        self.assertEqual(res.depth, 2)
        self.assertGreater(len(res.headings), 1000)
        self.assertEqual(res.headings[0].line_no, 5)
        self.assertTrue(res.headings[0].title.startswith("第一卷："))
        self.assertFalse(any(heading.title == "85、57、86。" for heading in res.headings))
        self.assertTrue(any(heading.title == "1.变成血族萝莉" for heading in res.headings))

    def test_mixed_volume_units(self):
        res = result("我不想和你一起重生")
        self.assertEqual(res.depth, 2)
        volumes = [heading for heading in res.headings if heading.level == 1]
        self.assertEqual(len(volumes), 15)
        self.assertFalse(any(heading.title.startswith("第三部电影") for heading in res.headings))
        self.assertTrue(any(heading.title.startswith("第三卷") for heading in volumes))

    def test_dialogue_and_sound_effects_are_not_headings(self):
        res = result("最后血猎")
        self.assertEqual(res.depth, 1)
        self.assertEqual(res.headings[0].title, "序章 真的没什么值得期待的")
        self.assertFalse(any(heading.title in ("磅！", "……") for heading in res.headings))
        self.assertGreater(len(res.headings), 380)

    def test_repeated_chapter_numbers_across_arcs(self):
        res = result("英雄？我早就不当了")
        self.assertEqual(res.depth, 1)
        self.assertEqual(len(res.headings), 1088)
        self.assertFalse(any(heading.title == "2..sf轻小说" for heading in res.headings))
        self.assertFalse(any(heading.title == "第一卷" for heading in res.headings))
        self.assertGreater(sum(1 for heading in res.headings if heading.title == "第一章"), 5)

    def test_no_heading_file_stays_single_section(self):
        res = result("超级英雄")
        self.assertEqual(res.depth, 1)
        self.assertEqual(len(res.headings), 1)
        self.assertEqual(res.headings[0].line_no, 505)
        self.assertFalse(any("====" in heading.title for heading in res.headings))

    def test_toc_listing_does_not_swallow_first_chapter(self):
        lines = ["测试书 作者：某人", "", "目录"]
        lines.extend(f"第{i}章 标题{i}" for i in range(1, 9))
        lines.append("")
        for i in range(1, 9):
            lines.extend([f"第{i}章 标题{i}", f"这是第{i}章的正文内容，用来测试目录列表识别。", ""])
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            path = Path(tmp) / "book.txt"
            path.write_text("\n".join(lines), encoding="utf-8")
            res = detect(read_document(path), DetectOptions())
        self.assertEqual([h.line_no for h in res.headings], [13, 16, 19, 22, 25, 28, 31, 34])

    def test_prefixed_chapter_headings(self):
        res = detect_text(
            "\n".join(
                [
                    "测试书",
                    "星之章：第1章 起点",
                    "正文" * 20,
                    "星之章：第2章 继续",
                    "正文" * 20,
                    "星之章：第3章 结束",
                ]
            )
        )
        self.assertEqual([h.title for h in res.headings], [
            "星之章：第1章 起点",
            "星之章：第2章 继续",
            "星之章：第3章 结束",
        ])

    def test_markdown_chapter_headings(self):
        res = detect_text(
            "\n".join(
                [
                    "# 测试书",
                    "## 第1章 起点",
                    "正文" * 20,
                    "## 第2章 继续",
                    "正文" * 20,
                    "## 第3章 结束",
                ]
            )
        )
        self.assertEqual([h.title for h in res.headings], [
            "第1章 起点",
            "第2章 继续",
            "第3章 结束",
        ])

    def test_volume_hash_chapter_headings(self):
        res = detect_text(
            "\n".join(
                [
                    "第一卷 开端",
                    "第一卷#第一章 一",
                    "正文" * 20,
                    "第一卷#第二章 二",
                    "正文" * 20,
                    "第二卷 继续",
                    "第二卷#第一章 三",
                    "正文" * 20,
                    "第二卷#第二章 四",
                ]
            )
        )
        self.assertEqual(res.depth, 2)
        self.assertEqual(len([h for h in res.headings if h.level == 1]), 2)
        self.assertEqual(len([h for h in res.headings if h.level == 2]), 4)

    def test_chapter_near_image_links_is_not_ad(self):
        res = detect_text(
            "\n".join(
                [
                    "[img=700,819]https://example.com/a.jpg[/img]",
                    "",
                    "[img=700,700]https://example.com/b.jpg[/img]",
                    "",
                    "第一章 起点",
                    "正文" * 20,
                    "",
                    "第二章 继续",
                    "正文" * 20,
                ]
            )
        )
        self.assertEqual([h.title for h in res.headings], ["第一章 起点", "第二章 继续"])

    def test_inline_ordered_list_inside_prose_is_not_headings(self):
        res = detect_text(
            "\n".join(
                [
                    "第一章 起点",
                    "",
                    "正文" * 20,
                    "",
                    "请自以下六个生活技能中挑选其中之一：",
                    "1.初级宠物调教",
                    "2.初级草药学",
                    "3.初级武器锻造",
                    "“……”",
                    "我看了看第五个栏位，莞尔一笑。",
                    "",
                    "第二章 继续",
                    "",
                    "正文" * 20,
                    "",
                ]
            )
        )
        self.assertEqual([h.title for h in res.headings], ["第一章 起点", "第二章 继续"])

    def test_speaker_suffix_in_chapter_title(self):
        res = detect_text(
            "\n".join(
                [
                    "1. 失业人士(哑巴)",
                    "",
                    "正文" * 20,
                    "",
                    "2. 父亲、牧人。（小蓝）",
                    "",
                    "正文" * 20,
                    "",
                    "3. 回信（小蓝）",
                    "",
                    "正文" * 20,
                    "",
                ]
            )
        )
        self.assertEqual(
            [h.title for h in res.headings],
            ["1. 失业人士(哑巴)", "2. 父亲、牧人。（小蓝）", "3. 回信（小蓝）"],
        )

    def test_chapter_title_ending_with_full_stop(self):
        res = detect_text(
            "\n".join(
                [
                    "第一章 起点",
                    "正文" * 20,
                    "第37章：又一次昏迷。",
                    "正文" * 20,
                    "第38章：受不了了，和秦黛爆了。",
                    "正文" * 20,
                    "第39章：收尾",
                    "正文" * 20,
                ]
            )
        )
        self.assertEqual(
            [h.title for h in res.headings],
            ["第一章 起点", "第37章：又一次昏迷。", "第38章：受不了了，和秦黛爆了。", "第39章：收尾"],
        )

    def test_volume_prefixed_announcements_are_not_volumes(self):
        res = detect_text(
            "\n".join(
                [
                    "第一卷 : 第一章 起点",
                    "正文" * 20,
                    "第一卷 : 第二章 继续",
                    "正文" * 20,
                    "第一卷 : 【悬赏】开个无上限悬赏~",
                    "正文" * 20,
                    "第一卷 : 第三章 收尾",
                    "正文" * 20,
                ]
            )
        )
        self.assertEqual(
            [h.title for h in res.headings], ["第一章 起点", "第二章 继续", "第三章 收尾"]
        )

    def test_author_invented_day_style(self):
        parts = ["画师哥哥的变身日常 作者：稚骨ぃ", ""]
        for number in range(1, 11):
            parts += [f"Day.{number} 第{number}天的故事", "", "正文" * 20, ""]
        res = detect_text("\n".join(parts))
        self.assertEqual(
            [h.title for h in res.headings], [f"Day.{n} 第{n}天的故事" for n in range(1, 11)]
        )

    def test_punctuated_label_titles_are_kept(self):
        titles = ["Day.1 进化！萝莉！", "Day.2 女孩子！？", "Day.3 夏日祭，end。", "Day.4 无"]
        titles += [f"Day.{n} 第{n}天" for n in range(5, 12)]
        parts = ["书名", ""]
        for title in titles:
            parts += [title, "", "正文" * 20, ""]
        res = detect_text("\n".join(parts))
        self.assertEqual([h.title for h in res.headings], titles)

    def test_learned_label_family_needs_only_three_lines(self):
        profile = Profile(labels=[LabelRule(stem="节拍")])
        res = detect_text(
            "\n".join(
                [
                    "节拍11 前奏",
                    "",
                    "正文" * 20,
                    "",
                    "节拍12 变奏",
                    "",
                    "正文" * 20,
                    "",
                    "节拍13 尾声",
                    "",
                    "正文" * 20,
                ]
            ),
            profile=profile,
        )
        self.assertEqual(
            [h.title for h in res.headings], ["节拍11 前奏", "节拍12 变奏", "节拍13 尾声"]
        )

    def test_profile_learns_author_labels_from_index(self):
        lines = ["书名 作者：某人", ""]
        entries_source: list[tuple[int, str]] = []
        for number in range(1, 6):
            title = f"节拍{number} 第{number}拍"
            entries_source.append((len(lines) + 1, title))
            lines += [title, "", "正文" * 20, ""]
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            path = Path(tmp) / "a.txt"
            path.write_text("\n".join(lines), encoding="utf-8")
            doc = read_document(path)
            res = detect(doc)
            self.assertEqual([h.title for h in res.headings], [])
            entries = [IndexEntry(line_no=line, title=title) for line, title in entries_source]
            profile = learn_profile(doc, entries, res)
            self.assertIn("节拍", {rule.stem for rule in profile.labels})
            saved = save_profile(profile, Path(tmp) / "p.json")
            loaded = load_profile(saved)
            res2 = detect_text(
                "\n".join(
                    [
                        "节拍7 骤雨",
                        "",
                        "正文" * 20,
                        "",
                        "节拍8 晴空",
                        "",
                        "正文" * 20,
                        "",
                        "节拍9 收束",
                        "",
                        "正文" * 20,
                    ]
                ),
                profile=loaded,
            )
        self.assertEqual([h.title for h in res2.headings], ["节拍7 骤雨", "节拍8 晴空", "节拍9 收束"])

    def test_suggest_labels_points_at_unrecognised_family(self):
        parts = ["书名", ""]
        for number in range(1, 4):
            parts += [f"节拍{number} 第{number}拍", "", "正文" * 20, ""]
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            path = Path(tmp) / "b.txt"
            path.write_text("\n".join(parts), encoding="utf-8")
            doc = read_document(path)
        res = detect(doc)
        self.assertEqual(res.headings, [])
        hints = suggest_labels(doc, res.candidates, minimum=3)
        self.assertEqual(hints[0][0], "节拍")
        self.assertEqual(hints[0][1], 3)


    def test_bracket_volume_markers(self):
        res = detect_text(
            "\n".join(
                [
                    "【第一卷】",
                    "",
                    "序章",
                    "",
                    "正文" * 20,
                    "",
                    "【第2.5卷 番外篇】",
                    "",
                    "后日谈",
                    "",
                    "正文" * 20,
                ]
            )
        )
        self.assertEqual([h.title for h in res.headings if h.level == 1], ["第一卷", "第2.5卷 番外篇"])

    def _indented_book(self, blank_before: bool) -> str:
        parts = ["书名 作者：某人", "", "\u3000简介" * 3, ""]
        for number in range(1, 9):
            if blank_before:
                parts.append("")
            parts.append(f"第{number}个早晨")
            for _ in range(28):
                parts.append("\u3000" + "正文" * 20)
        if blank_before:
            parts.append("")
        for _ in range(28):
            parts.append("\u3000" + "正文" * 20)
        return "\n".join(parts)

    def test_unnumbered_titles_by_indentation(self):
        res = detect_text(self._indented_book(blank_before=True))
        self.assertEqual(
            [h.title for h in res.headings], [f"第{n}个早晨" for n in range(1, 9)]
        )

    def test_indentation_needs_blank_separation(self):
        res = detect_text(self._indented_book(blank_before=False))
        self.assertEqual(res.headings, [])

    def test_part_lines_inherit_parent_title(self):
        parts = ["书名", ""]
        parts += ["\u3000" + "正文" * 20 for _ in range(20)]
        parts += ["", "内衣风波（1）"]
        parts += ["\u3000" + "正文" * 20 for _ in range(20)]
        parts += ["", "（2）"]
        parts += ["\u3000" + "正文" * 20 for _ in range(20)]
        parts += ["", "（3）"]
        parts += ["\u3000" + "正文" * 20 for _ in range(60)]
        for number in range(2, 8):
            parts += ["", f"第{number}个回合"]
            parts += ["\u3000" + "正文" * 20 for _ in range(20)]
        res = detect_text("\n".join(parts))
        titles = [h.title for h in res.headings]
        self.assertIn("内衣风波（1）", titles)
        self.assertIn("内衣风波（2）", titles)
        self.assertIn("内衣风波（3）", titles)

    def test_chapter_number_without_unit_promoted_by_sequence(self):
        parts = ["书名", ""]
        for number in range(1, 6):
            parts += [f"第{number} 回合{number}", "", "正文" * 20, ""]
        res = detect_text("\n".join(parts))
        self.assertEqual(
            [h.title for h in res.headings], [f"第{n} 回合{n}" for n in range(1, 6)]
        )

    def test_junk_prefix_before_chapter_number(self):
        res = detect_text(
            "\n".join(
                [
                    "第一章 起点",
                    "?·第二章 继续",
                    "正文" * 20,
                    "🍎 第三章 收尾",
                    "正文" * 20,
                ]
            )
        )
        self.assertEqual([h.title for h in res.headings], ["第一章 起点", "第二章 继续", "第三章 收尾"])

    def test_noisy_chapter_number_repaired_from_neighbours(self):
        res = detect_text(
            "\n".join(
                [
                    "第一章 起点",
                    "",
                    "正文" * 20,
                    "",
                    "第二章 继续",
                    "",
                    "正文" * 20,
                    "",
                    "第三qi章 收尾",
                    "",
                    "正文" * 20,
                    "",
                    "第四章 结尾",
                    "",
                    "正文" * 20,
                    "",
                ]
            )
        )
        self.assertEqual(
            [h.title for h in res.headings],
            ["第一章 起点", "第二章 继续", "第三章 收尾", "第四章 结尾"],
        )

    def test_web_tag_and_qi_numbering(self):
        res = detect_text(
            "\n".join(
                [
                    "[VOLUME] 第一卷 序篇章 开端",
                    "",
                    "[WEB] 第一期 双体同心",
                    "",
                    "正文" * 20,
                    "",
                    "[WEB] 【会长选举篇】 第二期 三急",
                    "",
                    "正文" * 20,
                    "",
                    "[WEB] 第三期 英雄救美",
                    "",
                    "正文" * 20,
                    "",
                    "[IMAGE] 001.jpg",
                    "",
                ]
            )
        )
        self.assertEqual(
            [h.title for h in res.headings],
            ["第一卷 序篇章 开端", "第一期 双体同心", "第二期 三急", "第三期 英雄救美"],
        )

    def test_chapter_title_with_trailing_ellipsis(self):
        res = detect_text(
            "\n".join(
                [
                    "第一章 起点",
                    "正文" * 20,
                    "第二章 继续",
                    "正文" * 20,
                    "第三章 今天更得还算早吧。。。",
                ]
            )
        )
        self.assertEqual(
            [h.title for h in res.headings],
            ["第一章 起点", "第二章 继续", "第三章 今天更得还算早吧。。。"],
        )

    def test_numeric_space_and_tilde_headings(self):
        space = detect_text("\n".join(["01 开始", "正文" * 20, "02 继续", "正文" * 20, "03 结束"]))
        tilde = detect_text("\n".join(["1~开始", "正文" * 20, "2~继续", "正文" * 20, "3~结束"]))
        self.assertEqual([h.title for h in space.headings], ["01 开始", "02 继续", "03 结束"])
        self.assertEqual([h.title for h in tilde.headings], ["1~开始", "2~继续", "3~结束"])

    def test_depth_override(self):
        flat = result("重生为美少女", depth=1)
        self.assertEqual(flat.depth, 1)
        self.assertTrue(all(heading.level == 2 for heading in flat.headings))
        forced = result("重生为美少女", depth=2)
        self.assertEqual(forced.depth, 2)
        self.assertTrue(any(heading.level == 1 for heading in forced.headings))


class IndexTests(unittest.TestCase):
    def test_index_roundtrip(self):
        doc = document("重生为美少女")
        res = detect(doc, DetectOptions())
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            index_path = write_index(doc, res, Path(tmp) / "book.toc.jsonl")
            entries = load_index(index_path)
            self.assertEqual(len(entries), len(res.headings))
            headings = apply_index(doc, entries)
            book = Book(doc, headings)
            book.build_tree()
            self.assertEqual(book.depth, 2)
            self.assertEqual(len(book.root.children), 7)
            self.assertEqual(len(book.root.children[0].children), 71)

    def test_manual_add_remove_and_edit(self):
        doc = document("重生为美少女")
        res = detect(doc, DetectOptions())
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            index_path = write_index(doc, res, Path(tmp) / "book.toc.jsonl")
            entries = load_index(index_path)
            entries = [entry for entry in entries if entry.line_no != 11]
            for entry in entries:
                if entry.line_no == 12:
                    entry.title = "改名后的第一章"
            entries.append(type(entries[0])(line_no=20, title="人工插入", level=2))
            headings = apply_index(doc, entries)
            self.assertEqual(headings[0].line_no, 12)
            self.assertEqual(headings[0].title, "改名后的第一章")
            self.assertIn("人工插入", [heading.title for heading in headings])

    def test_learn_profile_blacklist(self):
        doc = document("重生异世界")
        res = detect(doc, DetectOptions())
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            index_path = write_index(doc, res, Path(tmp) / "book.toc.jsonl")
            entries = load_index(index_path)
            removed = entries.pop(0)
            profile = learn_profile(doc, entries, res)
            self.assertIn(removed.title, profile.blacklist)
            profile_path = save_profile(profile, Path(tmp) / "book.profile.json")
            loaded = load_profile(profile_path)
            self.assertIsNotNone(loaded)
            self.assertIn(removed.title, loaded.blacklist)
            filtered = detect(doc, DetectOptions(profile=loaded))
            self.assertNotIn(removed.title, [heading.title for heading in filtered.headings])

    def test_learn_numeric_separator_pattern(self):
        doc = document("重生异世界")
        res = detect(doc, DetectOptions())
        entries = [entry for entry in load_index(write_index(doc, res, TEMP / "_learn.toc.jsonl"))]
        profile = learn_profile(doc, entries, res)
        self.assertTrue(any("[：:]" in rule.regex for rule in profile.patterns))


class ExportTests(unittest.TestCase):
    def test_markdown_html_epub(self):
        doc = document("重生为美少女")
        headings = detect(doc, DetectOptions()).headings
        book = Book(doc, headings)
        book.build_tree()
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            tmp_path = Path(tmp)
            md = export_markdown(book, tmp_path / "book.md")
            html_path = export_html(book, tmp_path / "book.html")
            epub_path = export_epub(book, tmp_path / "book.epub")

            md_text = md.read_text(encoding="utf-8")
            self.assertIn("# 重生为美少女后每天都在挨收拾", md_text)
            self.assertIn("## 简介", md_text)
            self.assertIn("不幸遭遇车祸后", md_text)
            self.assertIn("## 第一卷 欠债还……身？", md_text)
            self.assertIn("### 第一章 高兴早了", md_text)
            self.assertIn("毕业前最后一次聚会", md_text)

            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("<title>重生为美少女后每天都在挨收拾</title>", html_text)
            self.assertIn('<span>第一卷 欠债还……身？</span>', html_text)
            self.assertIn('id="ch0"', html_text)
            self.assertIn("不幸遭遇车祸后", html_text)
            self.assertIn('href="#ch12"', html_text)

            with zipfile.ZipFile(epub_path) as archive:
                names = archive.namelist()
                self.assertEqual(names[0], "mimetype")
                self.assertEqual(archive.infolist()[0].compress_type, zipfile.ZIP_STORED)
                self.assertIn("OEBPS/content.opf", names)
                self.assertIn("OEBPS/nav.xhtml", names)
                self.assertIn("OEBPS/toc.ncx", names)
                self.assertIn("OEBPS/text/front.xhtml", names)
                self.assertEqual(
                    sum(1 for name in names if name.startswith("OEBPS/text/ch")),
                    499,
                )
                for name in ("OEBPS/content.opf", "OEBPS/nav.xhtml", "OEBPS/toc.ncx", "OEBPS/text/ch0001.xhtml"):
                    ET.fromstring(archive.read(name))
                nav = archive.read("OEBPS/nav.xhtml").decode("utf-8")
                self.assertIn("<span>第一卷 欠债还……身？</span><ol>", nav)
                front = archive.read("OEBPS/text/front.xhtml").decode("utf-8")
                self.assertIn("不幸遭遇车祸后", front)
                opf = archive.read("OEBPS/content.opf").decode("utf-8")
                self.assertIn('idref="front"', opf)
                chapter = archive.read("OEBPS/text/ch0001.xhtml").decode("utf-8")
                self.assertIn("毕业前最后一次聚会", chapter)
                self.assertIn("<h1>第一章 高兴早了</h1>", chapter)

    def test_no_heading_fallback_export(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            tmp_path = Path(tmp)
            source = tmp_path / "plain.txt"
            source.write_text("无标题的书\n\n第一段正文。\n第二段正文。\n", encoding="utf-8")
            doc = read_document(source)
            book = Book(doc, [])
            book.build_tree()
            md = export_markdown(book, tmp_path / "book.md")
            html_path = export_html(book, tmp_path / "book.html")
            epub_path = export_epub(book, tmp_path / "book.epub")
            self.assertIn("第一段正文", md.read_text(encoding="utf-8"))
            self.assertIn("第一段正文", html_path.read_text(encoding="utf-8"))
            with zipfile.ZipFile(epub_path) as archive:
                self.assertEqual(
                    sum(1 for name in archive.namelist() if name.startswith("OEBPS/text/ch")),
                    1,
                )
                chapter = archive.read("OEBPS/text/ch0001.xhtml").decode("utf-8")
                self.assertIn("第一段正文", chapter)


if __name__ == "__main__":
    unittest.main()
