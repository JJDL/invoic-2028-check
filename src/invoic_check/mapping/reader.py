"""Reading with a memory: every element a rule uses is noted, and whatever is left over becomes a warning."""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from decimal import Decimal

from ..edifact.directory import load_directory
from ..edifact.tree import Group, Message, Segment
from ..model import Finding, MappedInvoice, Source, Status
from . import values
from .roles import CODES, FREE_TEXT, GROUPS, NAMES, QUIET

SERVICE = frozenset({"UNH", "UNS", "UNT"})
_LINE_BREAK = re.compile("[\n\r\u2028\u2029]")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ufffe\uffff]")  # tab and line breaks are not


@dataclass(frozen=True)
class Candidate:
    """One possible value of a term, with its evidence. target None: the raw text has no certain reading."""
    target: str | None
    sources: tuple[Source, ...]
    note: str = ""
    attrs: dict[str, str] = field(default_factory=dict)
    exact: bool = True      # False: another form even if the text is unchanged

    @property
    def raw(self) -> str:
        return " / ".join(s.raw for s in self.sources)


class Reader:
    def __init__(self, msg: Message):
        self.msg = msg
        self.directory, self.newest = load_directory(msg.directory), load_directory("D14B")
        self.names, self.codes = GROUPS[msg.directory], CODES[msg.directory]
        self.out = MappedInvoice(msg.ref, msg.directory)
        self.used: set[tuple[int, str, int]] = set()    # segment, element path, occurrence
        self.conditions: dict[int, tuple[str, ...]] = {}
        self.cells = {seg.index: self._cells(seg) for seg in msg.root.walk() if seg.tag not in SERVICE}

    # finding places
    def groups(self, role: str, parent: Group | None = None) -> list[Group]:
        name = self.names.get(role)
        return (parent or self.msg.root).subs(name) if name else []

    def find(self, groups: Iterable[Group], tag: str, **where) -> list[Segment]:
        """Segments directly in these groups; where: C507_2005="137" or a tuple of codes."""
        wanted = {k.lstrip("_").replace("_", "/"): (v,) if isinstance(v, str) else v
                  for k, v in where.items()}
        found = [s for g in groups for s in g.segs(tag) if all(s.get(p) in v for p, v in wanted.items())]
        for seg in found:
            self.conditions[seg.index] = (*self.conditions.get(seg.index, ()), *wanted)
        return found

    def use(self, seg: Segment, *paths: str) -> None:
        self.used.update((seg.index, p, 1) for p in (*paths, *self.conditions.get(seg.index, ())))

    # reading values
    def one(self, seg: Segment, *paths: str, n: int = 1, convert: values.Convert = values.text,
            free: bool | None = None, because: str = "", **attrs: str) -> Candidate | None:
        """The nth value of the first of these paths that is filled (elements moved between directories).

        Every value of the mapping passes here. free: whether it is free text; None means by element number.
        because: where an attribute comes from if the file does not state it itself.
        """
        path = next((p for p in paths if (seg.get(p, n) or "").strip()), None)
        if path is None:
            return None
        self.use(seg)
        self.used.add((seg.index, path, n))
        source = seg.source(path, n)
        element = path.rsplit("/", 1)[-1]
        broken = self._broken(seg, source, element in FREE_TEXT if free is None else free, element)
        target, note = (None, broken) if broken else convert(source.raw)
        return Candidate(target, (source,), "; ".join(filter(None, (note, because))), attrs)

    def whole(self, seg: Segment) -> list[Source]:
        """Every filled element of a segment as evidence, for content that is only understood as a whole."""
        self.used.update((seg.index, path, n) for path, n, _ in self.cells[seg.index])
        return [Source(seg.index, seg.tag, seg.group, f"{path}#{n}" if "/" in path or n > 1 else path, value,
                       seg.offset) for path, n, value in self.cells[seg.index]]

    def meaning(self, path: str, code: str) -> str:
        """The title of a code in this directory."""
        found = self.directory.code(path.rsplit("/", 1)[-1], code)
        return (found[0] or found[1]) if found else self.unlisted(path, code)[0]

    def unlisted(self, path: str, code: str) -> tuple[str, bool]:
        """What to say about a code this directory does not list, and whether a newer one lists it."""
        newer = self.newest.code(path.rsplit("/", 1)[-1], code)
        return (f"code {code} not listed in {self.msg.directory}"
                + (f", only in the newer {self.newest.name} ({newer[0] or newer[1]})" if newer else ""),
                bool(newer))

    def as_in_d14b(self, found: list[Candidate], what: str) -> list[Candidate]:
        """Values whose meaning only a D.14B convention gives (ruling 60): another form, with a warning."""
        if self.directory is self.newest or not found:
            return found
        note = f"{what} is a convention of {self.newest.name}, not of {self.msg.directory}"
        for c in found:
            self.warn(f"segment {c.sources[0].segment} ({c.sources[0].tag}): {note}; it was read that way")
        return inexact(found, note)

    def each(self, segs: Iterable[Segment], *paths: str, n: int = 1, convert: values.Convert = values.text,
             free: bool | None = None, **attrs: str) -> list[Candidate]:
        return [c for s in segs if (c := self.one(s, *paths, n=n, convert=convert, free=free, **attrs))]

    def joined(self, segs: Iterable[Segment], path: str, only: Iterable[int] = range(1, 10),
               note: str = "") -> list[Candidate]:
        """All parts of a text as one candidate, in file order; an empty list if there is none."""
        parts = [c for s in segs for n in only if (c := self.one(s, path, n=n))]
        if not parts:
            return []
        notes = [note] if note else []
        if len(parts) > 1:
            notes.append(f"{len(parts)} text parts joined with a blank")
        bad = [c.note for c in parts if c.target is None]
        target = None if bad else " ".join(c.target for c in parts)
        return [Candidate(target, tuple(s for c in parts for s in c.sources), "; ".join(bad or notes),
                          exact=not notes)]

    def numbers(self, segs: Iterable[Segment], path: str, **attrs: str) -> list[Candidate]:
        """The numbers these segments announce by qualifier. An empty one gives none, but a warning."""
        found = []
        for seg in segs:
            one = self.one(seg, path, convert=self.number, **attrs)
            if one is None:
                self.use(seg)
                self.warn(f"segment {seg.index} ({seg.tag}) names a number but does not give it")
            else:
                found.append(one)
        return found

    def number(self, raw: str) -> values.Converted:
        return values.number(raw, self.msg.decimal_mark)

    def date(self, seg: Segment) -> Candidate | None:
        found = self.one(seg, "C507/2380", convert=lambda raw: values.date(raw, seg.get("C507/2379")))
        if found:
            self.use(seg, "C507/2379")
        return found

    def dates(self, groups: Iterable[Group], *codes: str) -> list[Candidate]:
        return [c for s in self.find(groups, "DTM", C507_2005=codes) if (c := self.date(s))]

    def periods(self, groups: list[Group]) -> tuple[list[Candidate], list[Candidate]]:
        """Start and end: 167/168, 194/206, or both in one value (263)."""
        starts, ends = self.dates(groups, "167", "194"), self.dates(groups, "168", "206")
        for seg in self.find(groups, "DTM", C507_2005="263"):
            form = seg.get("C507/2379")
            for i, into in enumerate((starts, ends)):
                into.extend(self.each([seg], "C507/2380",
                                      convert=lambda raw, i=i, form=form: values.period(raw, form)[i]))
            self.use(seg, "C507/2379")
        return starts, ends

    # writing findings
    def missing(self, path: str, looked: str) -> None:
        self.add(path, Status.MISSING, None, [], note=f"not found; looked for {looked}")

    def add(self, path: str, status: Status, target: str | None, sources: Iterable[Source],
            attrs: dict[str, str] | None = None, note: str = "", added_by_tool: bool = False) -> None:
        term = path.rsplit("/", 1)[-1].split("[")[0]
        self.out.findings.append(Finding(term, path, status, target, list(sources), dict(attrs or {}), note,
                                         added_by_tool))

    def put(self, path: str, found: list[Candidate], looked: str = "",
            differ: Status = Status.CONFLICTING, why: str = "",
            key: Callable[[str], object] = str) -> str | None:
        """One finding from all candidates. No candidate: missing if `looked` says where, else nothing."""
        if not found:
            if looked:
                self.missing(path, looked)
            return None
        sources = list(dict.fromkeys(s for c in found for s in c.sources))
        attrs = {k: v for c in found for k, v in c.attrs.items()}
        notes = list(dict.fromkeys(c.note for c in found if c.note))
        target = found[0].target
        if any(c.target is None for c in found):
            status, target = Status.AMBIGUOUS, None
            notes = list(dict.fromkeys(c.note for c in found if c.target is None))
            notes += [f"beside it, {_says(c)}, which was not preferred" for c in found
                      if c.target is not None]
        elif len({(key(c.target), *sorted(c.attrs.items())) for c in found}) > 1:
            status, target = differ, None
            notes = ["different contents: " + "; ".join(map(_says, found)), why]
        elif all(c.exact and c.raw == target for c in found):
            status = Status.ONE_TO_ONE
        else:
            status = Status.DIFFERENT_FORM
            if not notes:
                notes = ["the same amount written with different digits"]
        self.add(path, status, target, sources, attrs, "; ".join(n for n in notes if n))
        return target

    def put_period(self, start: str, end: str, starts: list[Candidate], ends: list[Candidate]) -> None:
        """Both ends of a period. One without the other is missing, and an end before the start contradicts
        it (ruling 77)."""
        targets = {c.target for c in starts}, {c.target for c in ends}
        if all(len(t) == 1 and None not in t for t in targets) and min(targets[0]) > min(targets[1]):
            sources = list(dict.fromkeys(s for c in starts + ends for s in c.sources))
            for path in (start, end):
                self.add(path, Status.CONFLICTING, None, sources, note="the period ends before it starts: " +
                         f"from {min(targets[0])} to {min(targets[1])}")
            return
        self.put(start, starts, "DTM+167, 194 or 263; the period has only an end" if ends else "")
        self.put(end, ends, "DTM+168, 206 or 263; the period has only a start" if starts else "")

    def put_number(self, path: str, found: list[Candidate], looked: str = "") -> str | None:
        return self.put(path, found, looked, key=Decimal)

    def warn(self, text: str) -> None:
        self.out.warnings.append(text)

    # what is left over
    def _broken(self, seg: Segment, source: Source, free: bool, element: str) -> str:
        """Why the raw text has no certain meaning, whatever it says; "" if nothing is wrong."""
        why = []
        problem = seg.problem  # set by the parser for a misplaced segment (ruling 33)
        surplus = problem and problem.code == "too_many" and problem.segment == seg.index  # ruling 45
        if problem and not surplus:
            why.append(f"segment {seg.index} ({seg.tag}) stands in the wrong place, so what {source.raw!r} "
                       f"refers to is not certain: {problem}")
        if not free and _LINE_BREAK.search(source.raw):  # ruling 38
            why.append(f"{source.raw!r} in segment {seg.index} ({seg.tag}) contains a line break")
        elif not free and element not in NAMES and "\t" in source.raw:
            why.append(f"{source.raw!r} in segment {seg.index} ({seg.tag}) contains a tab")
        if _CONTROL.search(source.raw):  # ruling 51
            why.append(f"{source.raw!r} in segment {seg.index} ({seg.tag}) contains a control character")
        if "\ufffd" in source.raw:
            why.append(f"{source.raw!r} contains a character that cannot be read")
            why += [str(p) for p in self.msg.problems if p.segment == seg.index and p.code == "undecodable"]
        return "; ".join(why)

    def _cells(self, seg: Segment) -> list[tuple[str, int, str]]:
        """All filled elements of a segment in order: path, occurrence, value."""
        places = {place: (path, n) for path, found in self.directory.slots(seg.tag).items() if "[" not in path
                  for n, place in enumerate(found, 1)}
        return [(*places.get((i, j), (f"element {i + 1}/{j + 1}", 1)), value)
                for i, parts in enumerate(seg.elements) for j, value in enumerate(parts) if value]

    def leftovers(self) -> None:
        """Warn about parser problems and about every element that no rule read."""
        self.out.warnings.extend(str(p) for p in self.msg.problems)
        for seg in self.msg.root.walk():
            cells = self.cells.get(seg.index, [])
            left = [(p, n, v) for p, n, v in cells if (seg.index, p, n) not in self.used]
            left = [c for c in left if c[2] not in QUIET.get(c[0].rsplit("/", 1)[-1], ())]
            if not left or seg.tag == "CTA" and all(p == "3139" for p, _, _ in left):
                continue  # the kind of a contact alone tells nothing about the invoice
            code = next(((p, v) for p, _, v in cells if self.directory.has_codes(p.rsplit("/", 1)[-1])), None)
            name = seg.tag
            if code:
                name = f"{seg.tag}+{code[1]} ({self.meaning(*code)})"
                left = [c for c in left if (c[0], c[2]) != code] or left
            content = ", ".join(f"{p}{f'#{n}' if n > 1 else ''} = {v!r}" for p, n, v in left)
            self.warn(f"segment {seg.index}{f' in {seg.group}' if seg.group else ''}: {name} "
                      f"not used: {content}")


def _says(c: Candidate) -> str:
    return f"segment {c.sources[0].segment} ({c.sources[0].tag}) says {c.raw!r}"


def inexact(found: list[Candidate], note: str) -> list[Candidate]:
    """The same candidates, marked as another form with a reason."""
    return [replace(c, exact=False, note="; ".join(filter(None, (c.note, note)))) for c in found]


def unclear(found: list[Candidate], note: str) -> list[Candidate]:
    """The same candidates without a certain reading. A reason they already had stays in the note."""
    return [replace(c, target=None, note="; ".join(filter(None, (c.note if c.target is None else "", note))))
            for c in found]
