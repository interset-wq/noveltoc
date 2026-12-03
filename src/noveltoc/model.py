"""Core data model for a parsed novel and its table of contents."""

from __future__ import annotations

from dataclasses import dataclass, field

from .reader import Document


@dataclass(slots=True)
class Heading:
    line_no: int
    title: str
    level: int = 2
    confidence: float = 1.0
    reason: str = ""
    kind: str = "chapter"
    source: str = "auto"
    char_offset: int = 0

    def to_dict(self) -> dict:
        return {
            "line": self.line_no,
            "char_offset": self.char_offset,
            "title": self.title,
            "level": self.level,
            "confidence": round(self.confidence, 3),
            "kind": self.kind,
            "reason": self.reason,
            "source": self.source,
        }


@dataclass(slots=True)
class TocNode:
    title: str
    level: int
    line_no: int = 0
    char_offset: int = 0
    confidence: float = 1.0
    kind: str = "chapter"
    source: str = "auto"
    body_start: int = 0
    body_end: int = 0
    children: list[TocNode] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = {
            "title": self.title,
            "level": self.level,
            "line": self.line_no,
            "char_offset": self.char_offset,
            "confidence": round(self.confidence, 3),
            "kind": self.kind,
            "source": self.source,
            "body_start": self.body_start,
            "body_end": self.body_end,
        }
        if self.children:
            data["children"] = [child.to_dict() for child in self.children]
        return data


@dataclass(slots=True)
class Book:
    document: Document
    headings: list[Heading]
    root: TocNode | None = None

    @property
    def title(self) -> str:
        return self.document.title

    @property
    def author(self) -> str:
        return self.document.author

    @property
    def encoding(self) -> str:
        return self.document.encoding

    @property
    def depth(self) -> int:
        return 2 if any(heading.level == 1 for heading in self.headings) else 1

    def build_tree(self) -> TocNode:
        self.root = build_tree(self.headings)
        self._fill_bodies()
        return self.root

    def _fill_bodies(self) -> None:
        """Compute body bounds (heading line excluded, next heading excluded)."""
        sorted_headings = sorted(self.headings, key=lambda h: h.line_no)
        for index, heading in enumerate(sorted_headings):
            line = self.document.line(heading.line_no)
            start = line.end
            if index + 1 < len(sorted_headings):
                end = self.document.line(sorted_headings[index + 1].line_no).start
            else:
                end = len(self.document.text)
            node = self._find_node(heading.line_no) if self.root else None
            if node is not None:
                node.body_start = start
                node.body_end = end
                node.char_offset = line.start
            heading.char_offset = line.start

    def _find_node(self, line_no: int) -> TocNode | None:
        if self.root is None:
            return None
        stack = [self.root]
        while stack:
            node = stack.pop()
            if node.line_no == line_no:
                return node
            stack.extend(node.children)
        return None

    def to_dict(self) -> dict:
        if self.root is None:
            self.build_tree()
        return {
            "title": self.title,
            "author": self.author,
            "encoding": self.encoding,
            "depth": self.depth,
            "source": str(self.document.path),
            "chapters": len([h for h in self.headings if h.level >= 2]),
            "volumes": len([h for h in self.headings if h.level == 1]),
            "toc": [node.to_dict() for node in (self.root.children if self.root else [])],
        }


def build_tree(headings: list[Heading]) -> TocNode:
    root = TocNode(title="", level=0, kind="root")
    volume: TocNode | None = None
    for heading in sorted(headings, key=lambda item: item.line_no):
        node = TocNode(
            title=heading.title,
            level=heading.level,
            line_no=heading.line_no,
            char_offset=heading.char_offset,
            confidence=heading.confidence,
            kind=heading.kind,
            source=heading.source,
        )
        if heading.level <= 1:
            root.children.append(node)
            volume = node
        elif volume is not None:
            volume.children.append(node)
        else:
            root.children.append(node)
    return root
