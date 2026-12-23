"""Segments to segment groups, by walking the INVOIC structure of the directory named in UNH.

Addressing elements (Segment.get, .source, .first, .all):
  "1004"            stand-alone element 1004, never the one inside a composite
  "C106/1004"       element 1004 inside composite C106
  "C080/3036", n=2  second 3036 of the segment, counted by position, whether filled or not
  "C212/7140", n=2  counts through all C212 of the segment: the 7140 of the second C212
  "C212[2]/7140"    the same place, by naming the second C212; n then counts inside that composite
An empty element is absent (None).
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from ..model import Source
from .directory import CHECKED, Directory, GroupDef, SegmentDef, load_directory
from .lexer import BinaryObject, Interchange, Problem, RawSegment, lex

UNPLACED = "UNPLACED"  # name of the group that holds segments which fit nowhere
_PATH = re.compile(r"[0-9]{4}|[A-Z][0-9]{3}(\[[1-9]\])?/[0-9]{4}")


class Segment:
    __slots__ = ("_raw", "_slots", "group")

    def __init__(self, raw: RawSegment, directory: Directory | None, group: str = ""):
        self._raw, self.group = raw, group
        self._slots = directory.slots(raw.tag) if directory else {}

    tag = property(lambda self: self._raw.tag)
    index = property(lambda self: self._raw.index)
    offset = property(lambda self: self._raw.offset)
    raw = property(lambda self: self._raw.raw)
    elements = property(lambda self: self._raw.elements)

    def __repr__(self) -> str:
        return f"<{self.index} {self.group or 'message'} {self.raw[:60]}>"

    def _at(self, slot: tuple[int, int]) -> str | None:
        elements, (i, j) = self._raw.elements, slot
        return (elements[i][j] or None) if i < len(elements) and j < len(elements[i]) else None

    def _places(self, path: str) -> list[tuple[int, int]]:
        places = self._slots.get(path)
        if places is None and not _PATH.fullmatch(path):
            raise ValueError(f"not an element path: {path!r}")
        return places or []

    def get(self, path: str, n: int = 1) -> str | None:
        """Value of the nth occurrence; None if empty or if this directory has no such element here."""
        if n < 1:
            raise ValueError("occurrences count from 1")
        places = self._places(path)
        return self._at(places[n - 1]) if n <= len(places) else None

    def all(self, path: str) -> list[tuple[int, str]]:
        """Every filled occurrence as (n, value)."""
        return [(n, v) for n, slot in enumerate(self._places(path), 1) if (v := self._at(slot)) is not None]

    def which(self, *paths: str) -> str | None:
        """The first of these paths that has a value: which("C106/1004", "1004")."""
        return next((p for p in paths if self.get(p) is not None), None)

    def first(self, *paths: str) -> str | None:
        """Value at the first of these paths that has one, for elements that moved between directories."""
        path = self.which(*paths)
        return self.get(path) if path else None

    def source(self, path: str, n: int = 1) -> Source:
        """Position record; raw is "" if the element is absent."""
        name = f"{path}#{n}" if "/" in path or n > 1 else path
        return Source(self.index, self.tag, self.group, name, self.get(path, n) or "", self.offset)


@dataclass
class Group:
    name: str                       # "SG26"; "" for the message itself
    index: int                      # 1-based among groups of this name under the same parent
    path: str                       # "SG26[3]/SG29[1]"; "" for the message itself
    segments: list[Segment] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    section: str = ""               # "header", "detail" (from LIN) or "summary" (after UNS)

    @property
    def tag(self) -> str:
        """The trigger segment, the same in every directory while group numbers move."""
        return self.segments[0].tag if self.segments else ""

    def segs(self, tag: str) -> list[Segment]:
        """Segments directly in this group, not those of its subgroups."""
        return [s for s in self.segments if s.tag == tag]

    def subs(self, name: str, section: str | None = None) -> list[Group]:
        """Direct subgroups by name ("SG2") or by trigger ("NAD"); a trigger never finds UNPLACED."""
        return [g for g in self.groups if (g.name == name or g.tag == name and g.name != UNPLACED)
                and section in (None, g.section)]

    def walk(self) -> Iterator[Segment]:
        """All segments of this group and its subgroups in file order."""
        found = list(self.segments)
        for group in self.groups:
            found.extend(group.walk())
        return iter(sorted(found, key=lambda s: s.index))


@dataclass
class Message:
    ref: str                        # UNH 0062
    directory: str                  # "D01B"
    association: str                # UNH 0057, e.g. "EAN010"
    root: Group
    problems: list[Problem]
    type: str = "INVOIC"
    interchange: Interchange | None = field(default=None, repr=False)
    objects: list[BinaryObject] = field(default_factory=list)  # UNO ... UNP attachments after this message

    @property
    def decimal_mark(self) -> str:
        return self.interchange.decimal_mark if self.interchange else "."


def parse(data: bytes) -> list[Message]:
    """All messages of all interchanges in a file.

    Problems outside any message are repeated in each message of their interchange.
    """
    return [message for ic in lex(data) for message in _messages(ic)]


def _messages(ic: Interchange) -> list[Message]:
    first = ic.segments[0].index
    owned: dict[int, list[Problem]] = {}
    shared: list[Problem] = []
    owner = {i: start for start, end in ic.messages for i in range(start, end)}
    for problem in ic.problems:
        start = owner.get(problem.segment - first)
        (shared if start is None else owned.setdefault(start, [])).append(problem)
    starts = [start for start, _ in ic.messages[1:]] + [len(ic.segments)]
    out = []
    for (start, end), following in zip(ic.messages, starts, strict=True):
        message = _build(ic, ic.segments[start:end])
        message.problems = sorted(shared + owned.get(start, []) + message.problems, key=lambda p: p.segment)
        message.objects = [o for o in ic.objects if end <= o.segment - first < following]
        out.append(message)
    return out


def _build(ic: Interchange, raws: list[RawSegment]) -> Message:
    unh = raws[0]
    ident = (unh.elements[1] if len(unh.elements) > 1 else []) + [""] * 5
    kind, name, association = ident[0], ident[1] + ident[2], ident[4]
    problems: list[Problem] = []

    def problem(code: str, text: str) -> None:
        problems.append(Problem(code, text, unh.index, unh.offset))

    directory = None
    if kind != "INVOIC":
        problem("message_type", f"message type {kind!r} is not INVOIC; its segments were not interpreted")
    else:
        try:
            directory = load_directory(name)
            if name not in CHECKED:
                problem("unchecked_directory", f"the element positions of directory {name} have not been "
                        f"checked (only {', '.join(CHECKED)}); values may be read from the wrong place")
        except LookupError:
            problem("unknown_directory", f"directory {name!r} is not available; its segments were not read")
    root = Group("", 1, "")
    if directory:
        walker = _Walker(directory, root, problems)
        for raw in raws:
            walker.place(raw)
        walker.finish()
    else:
        root.segments = [Segment(unh, None)]
        root.groups = [Group(UNPLACED, 1, f"{UNPLACED}[1]")]
        root.groups[0].segments = [Segment(raw, None, f"{UNPLACED}[1]") for raw in raws[1:]]
    ref = unh.elements[0][0] if unh.elements else ""
    return Message(ref, name, association, root, problems, kind, ic)


@dataclass
class _Open:
    """A group being filled: where the pointer stands and how often each child occurred."""
    group: Group
    rule: GroupDef
    at: int = 0
    counts: dict[int, int] = field(default_factory=dict)


class _Walker:
    """EDIFACT rule: from the last segment look forward, then in the enclosing group, which may repeat.

    The pointer never crosses UNS except by UNS itself, so TAX or MOA cannot slip between the sections.
    """

    def __init__(self, directory: Directory, root: Group, problems: list[Problem]):
        self.directory, self.problems = directory, problems
        self.stack = [_Open(root, directory.invoic)]
        self.opened = list(self.stack)
        self.uns = next(i for i, c in enumerate(directory.invoic.children) if c.tag == "UNS")
        self.unplaced: Group | None = None

    def problem(self, code: str, text: str, raw: RawSegment | Segment) -> None:
        self.problems.append(Problem(code, text, raw.index, raw.offset))

    def place(self, raw: RawSegment) -> None:
        self.check_layout(raw)
        for depth in range(len(self.stack) - 1, -1, -1):
            level = self.stack[depth]
            for i in range(level.at, len(level.rule.children)):
                child = level.rule.children[i]
                if child.tag == raw.tag and level.counts.get(i, 0) < child.max:
                    level.at = i
                    self.attach(raw, depth, i)
                    return
                if depth == 0 and i == self.uns and i > level.at and raw.tag != "UNT":
                    break
        self.misfit(raw)

    def attach(self, raw: RawSegment, depth: int, i: int, keep_open: bool = False) -> None:
        level = self.stack[depth]
        child = level.rule.children[i]
        level.counts[i] = nth = level.counts.get(i, 0) + 1
        if not keep_open:
            del self.stack[depth + 1:]
        if isinstance(child, SegmentDef):
            level.group.segments.append(Segment(raw, self.directory, level.group.path))
            return
        path = f"{level.group.path}/{child.name}[{nth}]".lstrip("/")
        section = level.group.section
        if depth == 0:
            section = "summary" if i > self.uns else "detail" if child.tag == "LIN" else "header"
        group = Group(child.name, nth, path, [Segment(raw, self.directory, path)], section=section)
        level.group.groups.append(group)
        self.stack.append(_Open(group, child, 0, {0: 1}))
        self.opened.append(self.stack[-1])

    def misfit(self, raw: RawSegment) -> None:
        """Too many or out of order: keep it in the innermost open group that knows it, and say so."""
        for depth in range(len(self.stack) - 1, -1, -1):
            level = self.stack[depth]
            size = len(level.rule.children)
            choices = range(1, size)  # not the trigger: that would be a new group, one level up
            if depth == 0:
                choices = range(self.uns) if level.at < self.uns else range(self.uns, size)
            for i in choices:
                child = level.rule.children[i]
                if child.tag != raw.tag:
                    continue
                where = level.group.path or "the message"
                if level.counts.get(i, 0) >= child.max:
                    self.problem("too_many", f"{raw.tag} occurs more than {child.max} times in {where}", raw)
                else:
                    self.problem("out_of_order", f"{raw.tag} is out of order in {where}", raw)
                if isinstance(child, GroupDef):
                    level.at = i
                self.attach(raw, depth, i, keep_open=isinstance(child, SegmentDef))
                return
        if self.unplaced is None:
            self.unplaced = Group(UNPLACED, 1, f"{UNPLACED}[1]")
            self.stack[0].group.groups.append(self.unplaced)
        self.unplaced.segments.append(Segment(raw, self.directory, self.unplaced.path))
        self.problem("unplaced", f"{raw.tag} has no place here in INVOIC {self.directory.name}; "
                     f"kept in group {UNPLACED}", raw)

    def check_layout(self, raw: RawSegment) -> None:
        layout = self.directory.layouts.get(raw.tag)
        if layout is None:
            return  # an unknown segment ends up unplaced, which is reported
        for i, parts in enumerate(raw.elements):
            known = max(len(layout[i].parts), 1) if i < len(layout) else 0
            for j, value in enumerate(parts[known:], known + 1):
                if value:
                    self.problem("unknown_element", f"{raw.tag} element {i + 1}, component {j} holds "
                                 f"{value[:30]!r} but {self.directory.name} defines nothing there", raw)

    def finish(self) -> None:
        for level in self.opened:
            for i, child in enumerate(level.rule.children):
                if child.required and not level.counts.get(i) and child.tag != "UNT":
                    self.problem("required_missing", f"required segment {child.tag} is missing in "
                                 f"{level.group.path or 'the message'}", level.group.segments[0])
