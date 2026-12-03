"""Command line interface for noveltoc."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .detect import DetectionResult, DetectOptions, detect
from .export import export_epub, export_html, export_markdown
from .indexfile import apply_index, learn_profile, load_index, write_index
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
    )


def _book_from_detection(document, result: DetectionResult) -> Book:
    book = Book(document=document, headings=result.headings)
    book.build_tree()
    return book


def cmd_extract(args: argparse.Namespace) -> int:
    document = read_document(args.book)
    options = _detect_options(args)
    result = detect(document, options)
    output = Path(args.output) if args.output else document.path.with_suffix(".toc.jsonl")
    write_index(
        document,
        result,
        output,
        include_rejected=not args.no_rejected,
    )
    book = _book_from_detection(document, result)
    print(
        f"wrote {output} | depth={result.depth} volumes={book.to_dict()['volumes']} "
        f"chapters={book.to_dict()['chapters']} encoding={document.encoding}"
    )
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


def cmd_learn(args: argparse.Namespace) -> int:
    document = read_document(args.book)
    entries = load_index(args.index)
    options = _detect_options(args, include_depth=False)
    result = detect(document, options)
    profile = learn_profile(document, entries, result)
    output = Path(args.output) if args.output else document.path.with_suffix(".profile.json")
    save_profile(profile, output)
    print(
        f"wrote {output} | patterns={len(profile.patterns)} "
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
        export_epub(book, output)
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
    extract.add_argument("--json", action="store_true", help="also print the TOC JSON")
    _add_detect_arguments(extract)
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
    _add_detect_arguments(convert)
    convert.set_defaults(func=cmd_convert)

    inspect = sub.add_parser("inspect", help="show detected headings and rejected candidates")
    inspect.add_argument("book")
    inspect.add_argument("--limit", type=int, default=50)
    inspect.add_argument("--rejected", action="store_true")
    _add_detect_arguments(inspect)
    inspect.set_defaults(func=cmd_inspect)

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
