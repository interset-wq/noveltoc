"""Command line interface for noveltoc."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from . import __version__
from .audit import audit_paths, format_report
from .bench import normalize_title, score, simulate_edits
from .corpus import (
    assemble_novel,
    chapter_stats,
    epub_toc,
    load_fragments,
    paragraph_fragments,
    save_fragments,
)
from .detect import DetectionResult, DetectOptions, detect, suggest_labels
from .export import export_epub, export_html, export_markdown
from .indexfile import IndexEntry, apply_index, learn_profile, load_index, write_index
from .model import Book
from .profile import load_profile, save_profile
from .reader import read_document


def _depth_value(value: str) -> int | str:
    if value == "auto" or value == "keep":
        return value
    return int(value)


def _detect_options(args: argparse.Namespace, include_depth: bool = True) -> DetectOptions:
    profile = load_profile(args.profile) if getattr(args, "profile", None) else None
    return DetectOptions(
        min_confidence=getattr(args, "min_confidence", 0.60),
        allow_unnumbered=getattr(args, "allow_unnumbered", False),
        include_meta=getattr(args, "include_meta", False),
        profile=profile,
        depth=_depth_value(args.depth) if include_depth else "auto",
        wide=getattr(args, "wide", False),
    )


def _book_from_detection(document, result: DetectionResult) -> Book:
    book = Book(document=document, headings=result.headings)
    book.build_tree()
    return book


def cmd_extract(args: argparse.Namespace) -> int:
    document = read_document(args.book)
    output = Path(args.output) if args.output else document.path.with_suffix(".toc.jsonl")
    if args.index:
        # 编辑→重解析闭环：人工编辑后的 jsonl 即最终目录。重新读取书籍正文
        # 应用编辑（可修正 title/level、增删行），并归一化回写。
        entries = load_index(args.index)
        headings = apply_index(document, entries, depth=_depth_value(args.depth))
        lines = ["# noveltoc index v1 (applied)"]
        for heading in headings:
            entry = IndexEntry(
                heading.line_no, heading.title, heading.level, heading.confidence,
                heading.kind, heading.reason, heading.source,
            )
            lines.append(json.dumps(entry.to_dict(), ensure_ascii=False))
        output.write_text("\n".join(lines) + "\n", encoding="utf-8")
        book = Book(document=document, headings=headings)
        book.build_tree()
        stats = book.to_dict()
        print(
            f"applied {args.index} -> {output} | depth={book.depth} "
            f"volumes={stats['volumes']} chapters={stats['chapters']}"
        )
        return 0
    options = _detect_options(args)
    result = detect(document, options)
    wide = args.wide
    if wide is None:
        # 检测几乎一无所获时，多半是无编号体系的书：与其猜，不如把
        # 所有可能的标题都交给用户删
        wide = len(result.headings) < 8 and len(document.lines) >= 2000
        if wide:
            options = replace(options, wide=True)
            result = detect(document, options)
    output = Path(args.output) if args.output else document.path.with_suffix(".toc.jsonl")
    write_index(
        document,
        result,
        output,
        include_rejected=not args.no_rejected,
        wide=wide,
    )
    book = _book_from_detection(document, result)
    print(
        f"wrote {output} | depth={result.depth} volumes={book.to_dict()['volumes']} "
        f"chapters={book.to_dict()['chapters']} encoding={document.encoding}"
    )
    if wide:
        total = sum(1 for h in result.headings) + sum(
            1 for c in result.candidates if c.score > 0 and c.line_no not in {h.line_no for h in result.headings}
        )
        print(f"wide: {total} candidate lines — delete the ones that are not titles, then apply")
    if args.json:
        print(json.dumps(book.to_dict(), ensure_ascii=False, indent=2))
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    document = read_document(args.book)
    entries = load_index(args.index)
    headings = apply_index(document, entries, depth=_depth_value(args.depth))
    book = Book(document=document, headings=headings)
    book.build_tree()
    output = Path(args.output) if args.output else document.path.with_suffix(".toc.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(book.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {output} | depth={book.depth} headings={len(headings)}")
    if args.json:
        print(json.dumps(book.to_dict(), ensure_ascii=False, indent=2))
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    reports = audit_paths([Path(p) for p in args.paths])
    print(format_report(reports))
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "file": str(r.path),
                        "chapters": r.chapters,
                        "volumes": r.volumes,
                        "rejected": r.rejected,
                        "low_confidence": r.low_confidence,
                        "number_gaps": r.number_gaps,
                        "duplicate_numbers": r.duplicate_numbers,
                        "duplicate_titles": r.duplicate_titles,
                        "issues": r.issues,
                    }
                    for r in reports
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0


def cmd_learn(args: argparse.Namespace) -> int:
    document = read_document(args.book)
    entries = load_index(args.index)
    options = _detect_options(args, include_depth=False)
    result = detect(document, options)
    profile = learn_profile(document, entries, result)
    output = Path(args.output) if args.output else document.path.with_suffix(".profile.json")
    save_profile(profile, output)
    print(
        f"wrote {output} | patterns={len(profile.patterns)} labels={len(profile.labels)} "
        f"blacklist={len(profile.blacklist)} title_len={profile.title_len}"
    )
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    document = read_document(args.book)
    if args.index:
        entries = load_index(args.index)
        headings = apply_index(document, entries, depth=_depth_value(args.depth))
    else:
        options = _detect_options(args)
        result = detect(document, options)
        headings = result.headings
    book = Book(document=document, headings=headings)
    book.build_tree()

    format_name = args.format.lower()
    if args.output:
        output = Path(args.output)
    else:
        suffix = {"md": ".md", "html": ".html", "epub": ".epub"}[format_name]
        output = document.path.with_suffix(suffix)

    if format_name == "md":
        export_markdown(book, output)
    elif format_name == "html":
        export_html(book, output)
    elif format_name == "epub":
        export_epub(book, output, cover=args.cover)
    else:  # pragma: no cover - argparse restricts this
        raise ValueError(f"unsupported format: {args.format}")
    print(f"wrote {output} | format={format_name} depth={book.depth} headings={len(headings)}")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    document = read_document(args.book)
    options = _detect_options(args)
    result = detect(document, options)
    print(f"{document.path} | {document.encoding} | depth={result.depth}")
    for heading in result.headings[: args.limit]:
        print(
            f"{heading.line_no:>7} L{heading.level} {heading.confidence:.2f} "
            f"{heading.kind:<8} {heading.title}"
        )
    print(f"total headings: {len(result.headings)}")
    if args.suggest:
        print("-- unrecognised repeated shapes (teach these via learn) --")
        for stem, count, sample in suggest_labels(document, result.candidates):
            print(f"{count:>5}x  {stem!r:12} {sample}")
        if not result.headings or len(result.headings) < len(document.lines) / 2000:
            print(
                "hint: headings look sparse; try --allow-unnumbered, "
                "or extract/learn a corrected index"
            )
    if args.rejected:
        print("-- rejected candidates --")
        shown = 0
        for candidate in result.candidates:
            if candidate.score > 0:
                continue
            print(f"{candidate.line_no:>7} {candidate.score:.2f} {candidate.reason:<22} {candidate.clean}")
            shown += 1
            if shown >= args.limit:
                break
    return 0


def _add_detect_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--depth", choices=("auto", "1", "2"), default="auto")
    parser.add_argument("--allow-unnumbered", action="store_true")
    parser.add_argument("--include-meta", action="store_true")
    parser.add_argument("--profile", help="profile JSON learned from a corrected index")
    parser.add_argument("--min-confidence", type=float, default=0.60)


def cmd_fragment(args: argparse.Namespace) -> int:
    base_dir = Path(args.base)
    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    for path in sorted(base_dir.glob("*.txt")):
        document = read_document(path)
        result = detect(document, DetectOptions(min_confidence=0.60))
        heading_lines = {h.line_no for h in result.headings}
        frags = paragraph_fragments(document.text, heading_lines)
        out = out_dir / (path.stem + ".jsonl")
        save_fragments(frags, out)
        print(f"{path.name}: {len(frags)} fragments -> {out}")
    return 0


def cmd_chapterstats(args: argparse.Namespace) -> int:
    document = read_document(args.book)
    result = detect(document, DetectOptions(min_confidence=args.min_confidence))
    stats = chapter_stats(document, result)
    print(json.dumps({"book": document.title, **stats}, ensure_ascii=False, indent=2))
    return 0


def cmd_synthesize(args: argparse.Namespace) -> int:
    import json as _json

    toc = _json.loads(Path(args.toc).read_text(encoding="utf-8"))
    pool_dir = Path(args.pools)
    pool_files = toc.get("pools") or [p.name for p in sorted(pool_dir.glob("*.jsonl"))]
    pools = [load_fragments(pool_dir / name) for name in pool_files]
    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    # 书名统一为 vn_x：优先显式 name 参数，其次元信息里的 name，最后自动编号
    name = args.name or toc.get("name")
    if not name:
        existing = [p.stem for p in out_dir.glob("vn_*.txt")]
        indexes = [int(s.split("_")[1]) for s in existing if s.split("_")[1].isdigit()]
        name = f"vn_{max(indexes) + 1 if indexes else 1}"
    toc["title"] = name
    text, golden = assemble_novel(toc, pools)
    out_txt = out_dir / f"{name}.txt"
    out_txt.write_text(text, encoding="utf-8")
    golden_path = out_dir / f"{name}.golden.json"
    golden_path.write_text(
        _json.dumps({"book": name, "headings": golden["headings"]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"{out_txt} | chapters={len(golden['headings'])} golden={golden_path}")
    return 0


def cmd_epub_toc(args: argparse.Namespace) -> int:
    import json as _json

    toc = epub_toc(args.epub, seed=args.seed)
    if not toc["chapters"]:
        print("noveltoc: no TOC entries found in EPUB", file=sys.stderr)
        return 2
    out = (
        Path(args.output)
        if args.output
        else Path("corpus/toc") / f"{toc['title'] or Path(args.epub).stem}.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        _json.dumps(toc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{out} | chapters={len(toc['chapters'])}")
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    import json as _json

    variants_dir = Path(args.corpus) / "variants"
    report = []
    for txt in sorted(variants_dir.glob("*.txt")):
        golden_path = txt.with_suffix(".golden.json")
        if not golden_path.exists():
            print(f"skip (no golden): {txt.name}")
            continue
        golden = _json.loads(golden_path.read_text(encoding="utf-8"))
        document = read_document(txt)
        result = detect(document, DetectOptions(min_confidence=args.min_confidence))
        parsed = [h.to_dict() for h in result.headings]
        s = score(parsed, golden)
        sim = simulate_edits(parsed, golden)
        row = {"book": txt.stem, **s, **sim}
        report.append(row)
        print(
            f"{txt.stem}: P={s['precision']:.3f} R={s['recall']:.3f} F1={s['f1']:.3f} "
            f"level_err={s['level_errors']} fp={s['fp']} fn={s['fn']} "
            f"edits={sim['edits']} rounds={sim['rounds']}"
        )
    if args.json:
        print(_json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="noveltoc",
        description="Extract a TOC from Chinese web-novel txt files and export to md/html/epub.",
    )
    parser.add_argument("--version", action="version", version=f"noveltoc {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    extract = sub.add_parser("extract", help="detect headings and write an editable index")
    extract.add_argument("book")
    extract.add_argument("-o", "--output")
    extract.add_argument("--no-rejected", action="store_true", help="omit commented candidates")
    extract.add_argument(
        "--index",
        help="re-parse using a human-edited index: apply it as the final TOC and rewrite the jsonl",
    )
    extract.add_argument("--json", action="store_true", help="also print the TOC JSON")
    _add_detect_arguments(extract)
    extract.add_argument(
        "--wide",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="index every candidate as a live entry; auto when detection finds nothing",
    )
    extract.set_defaults(func=cmd_extract)

    apply = sub.add_parser("apply", help="apply a human-corrected index and write TOC JSON")
    apply.add_argument("book")
    apply.add_argument("index")
    apply.add_argument("-o", "--output")
    apply.add_argument("--depth", choices=("keep", "auto", "1", "2"), default="keep")
    apply.add_argument("--json", action="store_true", help="also print the TOC JSON")
    apply.set_defaults(func=cmd_apply, profile=None, min_confidence=0.60)

    learn = sub.add_parser("learn", help="learn a profile from a corrected index")
    learn.add_argument("book")
    learn.add_argument("index")
    learn.add_argument("-o", "--output")
    _add_detect_arguments(learn)
    learn.set_defaults(func=cmd_learn)

    convert = sub.add_parser("convert", help="convert to md, html or epub")
    convert.add_argument("book")
    convert.add_argument("-f", "--format", choices=("md", "html", "epub"), required=True)
    convert.add_argument("-o", "--output")
    convert.add_argument("--index", help="use a corrected index instead of auto detection")
    convert.add_argument(
        "--cover", help="cover image (jpg/png/gif/webp/svg) embedded into the EPUB"
    )
    _add_detect_arguments(convert)
    convert.set_defaults(func=cmd_convert)

    inspect = sub.add_parser("inspect", help="show detected headings and rejected candidates")
    inspect.add_argument("book")
    inspect.add_argument("--limit", type=int, default=50)
    inspect.add_argument("--rejected", action="store_true")
    inspect.add_argument("--suggest", action="store_true", help="list repeated 'prefix + number' shapes that were not recognised")
    inspect.add_argument(
        "--wide",
        action="store_true",
        help="also list weak candidates as headings, for previewing a wide index",
    )
    inspect.set_defaults(func=cmd_inspect)
    _add_detect_arguments(inspect)
    inspect.set_defaults(func=cmd_inspect)

    fragment = sub.add_parser("fragment", help="split corpus/base books into paragraph fragment pools")
    fragment.add_argument("--base", default="corpus/base")
    fragment.add_argument("-o", "--output", default="corpus/fragments")
    fragment.set_defaults(func=cmd_fragment)

    stats = sub.add_parser("chapterstats", help="chapter/paragraph size stats of a real novel")
    stats.add_argument("book")
    stats.add_argument("--min-confidence", type=float, default=0.60)
    stats.set_defaults(func=cmd_chapterstats, depth="auto", allow_unnumbered=False, include_meta=False, profile=None)

    epub_toc_cmd = sub.add_parser("epub-toc", help="extract a TOC table from a hand-made EPUB")
    epub_toc_cmd.add_argument("epub")
    epub_toc_cmd.add_argument("-o", "--output", help="output TOC table JSON (default: corpus/toc/<书名>.json)")
    epub_toc_cmd.add_argument("--seed", type=int, default=0, help="seed recorded into the TOC table")
    epub_toc_cmd.set_defaults(func=cmd_epub_toc)

    synthesize = sub.add_parser("synthesize", help="assemble a virtual novel from its TOC table")
    synthesize.add_argument("--toc", required=True, help="TOC table JSON (corpus/toc/*.json)")
    synthesize.add_argument("--pools", default="corpus/fragments")
    synthesize.add_argument("-o", "--output", default="corpus/variants")
    synthesize.add_argument("--name", help="book name (default: vn_x auto-numbered)")
    synthesize.set_defaults(func=cmd_synthesize)

    bench = sub.add_parser("bench", help="score parsed TOCs against corpus goldens")
    bench.add_argument("corpus", nargs="?", default="corpus")
    bench.add_argument("--json", action="store_true", help="also print the JSON report")
    bench.add_argument("--min-confidence", type=float, default=0.60)
    bench.set_defaults(func=cmd_bench, depth="auto", allow_unnumbered=False, include_meta=False, profile=None)

    audit = sub.add_parser("audit", help="scan .toc.jsonl indexes for suspicious TOC structure")
    audit.add_argument("paths", nargs="+", help="directories or .toc.jsonl files")
    audit.add_argument("--json", action="store_true", help="also print the per-file JSON report")
    audit.set_defaults(func=cmd_audit)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (OSError, TypeError, ValueError) as exc:
        print(f"noveltoc: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
