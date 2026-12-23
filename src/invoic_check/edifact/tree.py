"""Segments to segment groups, by walking the INVOIC structure of the directory named in UNH.

Addressing elements (Segment.get, .source, .first, .all):
  "1004"            stand-alone element 1004, never the one inside a composite
  "C106/1004"       element 1004 inside composite C106
  "C080/3036", n=2  second 3036 of the segment, counted by position, whether filled or not
  "C212/7140", n=2  counts through all C212 of the segment: the 7140 of the second C212
  "C212[2]/7140"    the same place, by naming the second C212; n then counts inside that composite
An empty element is absent (None).

Segment.problem is set if the place of the segment is in doubt: it is misplaced itself, or it follows a
misplaced one and may belong to that one. Its values must not be used without a warning.
"""
from __future__ import annotations

import re
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

from ..model import Source
from .directory import CHECKED, Directory, GroupDef, SegmentDef, load_directory
from .lexer import BinaryObject, Interchange, Problem, RawSegment, lex

UNPLACED = "UNPLACED"  # name of the group that holds segments which fit nowhere
SHARED = 20            # so many problems outside messages are repeated in every message
# problems of the interchange as a whole, even if their position lies in a message; also all at these segments
GENERAL = frozenset({"no_unb", "no_unz", "no_une", "text_after_unz", "unreadable_interchange"})
ENDS = frozenset({"UNB", "UNG", "UNE", "UNZ"})
# elements that hold a number: amount, price, price basis, tax rate, exchange rate, rate, percentage,
# quantity, control total, measure
NUMBERS = frozenset({"5004", "5118", "5284", "5278", "5402", "5420", "5482", "6060", "6066", "6314"})
_PATH = re.compile(r"[0-9]{4}|[A-Z][0-9]{3}(\[[1-9]\])?/[0-9]{4}")


class Segment:
    __slots__ = ("_raw", "_slots", "group", "problem")

    def __init__(self, raw: RawSegment, directory: Directory | None, group: str = "",
                 problem: Problem | None = None):
        self._raw, self.group, self.problem = raw, group, problem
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

    def paths(self) -> list[str]:
        """Every element path of this segment type in its directory, without the numbered forms."""
        return [p for p in self._slots if "[" not in p]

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

    Problems outside any message are repeated in each message of their interchange. If there are very many,
    a message gets those next to it, those of its functional group and of the interchange as a whole (two of
    each kind) and a count of the others, which stay in Message.interchange.problems.
    """
    return [message for ic in lex(data) for message in _messages(ic)]


def _messages(ic: Interchange) -> list[Message]:
    first = ic.segments[0].index
    owned: dict[int, list[Problem]] = {}
    shared: list[Problem] = []
    owner = {i: start for start, end in ic.messages for i in range(start, end)}
    for problem in ic.problems:
        start = owner.get(problem.segment - first)
        (shared if start is None or problem.code in GENERAL else owned.setdefault(start, [])).append(problem)
    places = [p.segment - first for p in shared]
    tags = [ic.segments[place].tag for place in places]
    kinds: Counter[tuple[str, str]] = Counter()
    everyone: list[int] = []
    for i, problem in enumerate(shared):
        if problem.code in GENERAL or tags[i] in ENDS:
            kind = (tags[i], problem.code)
            kinds[kind] += 1
            if kinds[kind] <= 2:
                everyone.append(i)
    group_ends = [place for place, tag in zip(places, tags, strict=True) if tag == "UNE"]
    objects = [o.segment - first for o in ic.objects]
    previous = 0
    starts = [start for start, _ in ic.messages[1:]] + [len(ic.segments)]
    out = []
    for (start, end), following in zip(ic.messages, starts, strict=True):
        message = _build(ic, ic.segments[start:end])
        near = shared
        if len(shared) > SHARED:
            chosen = {*everyone, *range(bisect_left(places, previous), bisect_left(places, start)),
                      *range(bisect_left(places, end), bisect_left(places, following))}
            for place in group_ends[(at := bisect_left(group_ends, end)):at + 1]:
                chosen.update(range(bisect_left(places, place), bisect_left(places, place + 1)))
            near = [shared[i] for i in sorted(chosen)]
            if len(near) < len(shared):
                near.append(Problem("more_problems", f"{len(shared) - len(near)} more problems stand "
                                    "elsewhere in the interchange, outside this message", first + start,
                                    ic.segments[start].offset))
        message.problems = sorted(near + owned.get(start, []) + message.problems, key=lambda p: p.segment)
        message.objects = ic.objects[bisect_left(objects, end):bisect_left(objects, following)]
        previous = end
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
            walker.last = raw
        walker.finish()
        _check_decimal_mark(ic, root, problems)
    else:
        root.segments = [Segment(unh, None)]
        root.groups = [Group(UNPLACED, 1, f"{UNPLACED}[1]")]
        root.groups[0].segments = [Segment(raw, None, f"{UNPLACED}[1]", problems[0]) for raw in raws[1:]]
    ref = unh.elements[0][0] if unh.elements else ""
    return Message(ref, name, association, root, problems, kind, ic)


def _check_decimal_mark(ic: Interchange, root: Group, problems: list[Problem]) -> None:
    """Numbers written with the mark that is not in force: reported once per message, never reinterpreted."""
    other = "," if ic.decimal_mark == "." else "."
    number = re.compile(r"[+-]?[\d.,]*\d[\d.,]*[+-]?")
    hits = [(s, path, value) for s in root.walk() for path in s.paths() if path[-4:] in NUMBERS
            for _, value in s.all(path) if other in value and number.fullmatch(value)]
    if hits:
        segment, path, value = hits[0]
        source = "in UNA" if ic.una_given else "by default, as the file has no UNA"
        more = f"; so do {len(hits) - 1} more values" if len(hits) > 1 else ""
        text = (f"{segment.tag} {path} {value!r} uses {other!r}, but the decimal mark is {ic.decimal_mark!r} "
                f"({source}){more}")
        problems.append(Problem("decimal_mark", text, segment.index, segment.offset))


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

    Doubt: after a misplaced segment, whatever follows may belong to it (or to a group whose first segment
    was lost), so it is marked too. Doubt ends at UNS or UNT, or where a new group opens at the top level that
    does not lie before the point already reached; after an unplaced segment only NAD or LIN can do that.
    """

    def __init__(self, directory: Directory, root: Group, problems: list[Problem]):
        self.directory, self.problems = directory, problems
        self.stack = [_Open(root, directory.invoic)]
        self.opened = list(self.stack)
        self.uns = next(i for i, c in enumerate(directory.invoic.children) if c.tag == "UNS")
        self.unplaced: Group | None = None
        self.doubt: Problem | None = None
        self.reached = 0      # top-level position before the misplaced segment
        self.lost = False     # that segment was unplaced
        self.last: RawSegment | None = None     # the segment before the one being placed

    def problem(self, code: str, text: str, raw: RawSegment | Segment) -> Problem:
        self.problems.append(Problem(code, text, raw.index, raw.offset))
        return self.problems[-1]

    def misplaced(self, problem: Problem, lost: bool = False) -> None:
        self.reached = max(self.reached if self.doubt else 0, self.stack[0].at)
        self.lost = lost or bool(self.doubt) and self.lost
        self.doubt = self.doubt or problem  # a new fault never replaces an older doubt

    def settle(self, depth: int, i: int, child: SegmentDef | GroupDef) -> None:
        """End the doubt if the segment about to be attached here is a firm landmark."""
        if child.tag in ("UNS", "UNT") or (depth == 0 and isinstance(child, GroupDef) and i >= self.reached
                                           and (not self.lost or child.tag in ("NAD", "LIN"))):
            self.doubt, self.lost = None, False

    def place(self, raw: RawSegment) -> None:
        self.check_layout(raw)
        for depth in range(len(self.stack) - 1, -1, -1):
            level = self.stack[depth]
            for i in range(level.at, len(level.rule.children)):
                child = level.rule.children[i]
                if child.tag == raw.tag and level.counts.get(i, 0) < child.max:
                    self.settle(depth, i, child)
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
            level.group.segments.append(Segment(raw, self.directory, level.group.path, self.doubt))
            return
        path = f"{level.group.path}/{child.name}[{nth}]".lstrip("/")
        section = level.group.section
        if depth == 0:
            section = "summary" if i > self.uns else "detail" if child.tag == "LIN" else "header"
        group = Group(child.name, nth, path, [Segment(raw, self.directory, path, self.doubt)],
                      section=section)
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
                    code, text = "too_many", f"{raw.tag} occurs more than {child.max} times in {where}"
                else:
                    code, text = "out_of_order", f"{raw.tag} is out of order in {where}"
                before = self.doubt, self.lost, self.reached
                self.misplaced(self.problem(code, text, raw))
                if isinstance(child, GroupDef):
                    level.at = i
                self.attach(raw, depth, i, keep_open=isinstance(child, SegmentDef))
                if (code == "too_many" and isinstance(child, SegmentDef) and self.last
                        and (raw.tag, raw.elements) == (self.last.tag, self.last.elements)):
                    self.doubt, self.lost, self.reached = before  # an identical twin (ruling 80)
                return
        if self.unplaced is None:
            self.unplaced = Group(UNPLACED, 1, f"{UNPLACED}[1]")
            self.stack[0].group.groups.append(self.unplaced)
        text = f"{raw.tag} has no place here in INVOIC {self.directory.name}; kept in group {UNPLACED}"
        self.misplaced(self.problem("unplaced", text, raw), lost=True)
        self.unplaced.segments.append(Segment(raw, self.directory, self.unplaced.path, self.doubt))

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
                    missing = self.problem("required_missing", f"required segment {child.tag} is missing in "
                                           f"{level.group.path or 'the message'}", level.group.segments[0])
                    if child.tag == "UNS":
                        self.doubt_totals(missing)

    def doubt_totals(self, missing: Problem) -> None:
        """Without UNS the totals run into the last group, and any MOA there may be the first of them."""
        groups = [g for g in self.stack[0].group.groups if g.name != UNPLACED]
        begun = False
        for segment in groups[-1].walk() if groups else ():
            begun = begun or segment.tag == "MOA"
            own = segment.problem and segment.problem.segment == segment.index
            if begun and (own or segment.problem is None):
                segment.problem = missing
