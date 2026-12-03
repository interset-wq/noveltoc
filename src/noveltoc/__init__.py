"""noveltoc - Chinese web-novel txt TOC extraction and export."""

from .api import BookResult, parse
from .detect import DetectOptions, detect
from .indexfile import IndexEntry, apply_index, load_index, write_index
from .model import Book, Heading, TocNode, build_tree
from .reader import Document, SourceLine, read_document

__all__ = [
    "Book",
    "BookResult",
    "DetectOptions",
    "Document",
    "Heading",
    "IndexEntry",
    "SourceLine",
    "TocNode",
    "apply_index",
    "build_tree",
    "detect",
    "load_index",
    "parse",
    "read_document",
    "write_index",
]

__version__ = "0.1.0"
