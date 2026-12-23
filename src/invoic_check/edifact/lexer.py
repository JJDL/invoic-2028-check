"""Bytes to segments: separators, release character, charset, envelope checks. Knows no message structure.

The file is viewed as ISO 8859-1, where one character is one byte: nothing is lost and every string index is
a byte offset. All separators are ASCII, so cutting there is safe in every supported charset; each value is
then decoded in the declared charset. A byte that charset does not define becomes U+FFFD and a problem
naming the byte. It is never replaced by a guess.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field

DEFAULT_UNA = ":+.? '"  # component, element, decimal mark, release, repetition (reserved), terminator
CHARSETS = {"UNOA": "ascii", "UNOB": "ascii", "UNOC": "iso8859-1", "UNOD": "iso8859-2", "UNOE": "iso8859-5",
            "UNOF": "iso8859-7", "UNOW": "utf-8", "UNOY": "utf-8"}
ENVELOPE = frozenset({"UNB", "UNG", "UNE", "UNZ", "UNO", "UNP"})
_BLANK = re.compile(r"[ \t\r\n]*")
_TAG = re.compile(r"[A-Z][A-Z0-9]{2}")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_BOM = "\xef\xbb\xbf"  # as seen in ISO 8859-1
_NEW = re.compile(f"(?:{_BOM})?[ \t\r\n]*(?:UNA|UNB[^A-Za-z0-9 \r\n])")        # inside an interchange
_START = re.compile(f"(?:{_BOM})?[ \t\r\n]*(?:UNA|UN[BGH][^A-Za-z0-9 \r\n])")  # between interchanges
_FIND_NEW = re.compile("UNA|UNB[^A-Za-z0-9 \r\n]")  # the same for searching, linear in runs of blanks
_FIND_START = re.compile(f"(?:{_BOM})?(?:UNA|UN[BGH][^A-Za-z0-9 \r\n])")
# a message header with any separators, wherever it stands
_HEADER = r"UNH([^A-Za-z0-9\s])[^\r\n]{0,35}?\1[A-Z]{6}[^A-Za-z0-9\s]"
_GAP = re.compile(r"\r?\n?")
_BREAK = re.compile(r"[\r\n]")
_BAD_BYTE = re.compile("[\udc80-\udcff]")


class EdifactError(Exception):
    """The file cannot be used at all."""

    def __init__(self, message: str, offset: int = 0):
        super().__init__(f"{message} (byte {offset})")
        self.message, self.offset = message, offset


class Problem(str):
    """Something wrong in a readable file. It is its own text; code, segment and offset are attributes."""
    code: str
    segment: int
    offset: int

    def __new__(cls, code: str, text: str, segment: int, offset: int) -> Problem:
        self = super().__new__(cls, f"segment {segment}, byte {offset}: {text}")
        self.code, self.segment, self.offset = code, segment, offset
        return self

    def __getnewargs__(self):  # keeps copy and pickle working
        head = f"segment {self.segment}, byte {self.offset}: "
        return self.code, str(self)[len(head):], self.segment, self.offset


@dataclass(slots=True)
class RawSegment:
    index: int                  # 1-based in the interchange, UNA not counted
    offset: int                 # byte offset of the tag
    tag: str
    elements: list[list[str]]   # without the tag; release characters resolved
    raw: str = ""               # as in the file, without terminator, release characters kept


@dataclass(frozen=True)
class BinaryObject:
    """An attachment between UNO and UNP (syntax version 4), exactly as it stood in the file."""
    segment: int                # index of its UNO segment
    reference: str              # UNO 0800, the package
    relates_to: str             # UNO 0802, e.g. the reference that EFI/RFF in the message quotes
    offset: int                 # byte offset of the data
    data: bytes = field(repr=False)

    @property
    def length(self) -> int:
        return len(self.data)


@dataclass
class Interchange:
    una: str                    # the six characters in force
    charset: str                # Python codec name
    segments: list[RawSegment]
    problems: list[Problem] = field(default_factory=list)
    messages: list[tuple[int, int]] = field(default_factory=list)  # slices of segments, UNH to UNT
    objects: list[BinaryObject] = field(default_factory=list)
    una_given: bool = False     # False: no UNA in the file, the default separators apply

    @property
    def decimal_mark(self) -> str:
        return self.una[2]


def lex(data: bytes) -> list[Interchange]:
    """All interchanges of a file, each with its own separators and charset.

    Segment numbers and offsets count through the whole file. Raises EdifactError only if there is no message.
    """
    text = data.decode("latin-1")
    has_control = bool(re.search("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text))
    found: list[Interchange] = []
    loose: list[tuple[str, str, int, int]] = []  # about content that is not a readable interchange
    failure: EdifactError | None = None
    count, pos = 0, _BLANK.match(text).end()
    if not _START.match(text, pos):
        raise EdifactError("not an EDIFACT file: it does not start with UNA, UNB, UNG or UNH", pos)
    while pos < len(text):
        search_from = pos
        if _START.match(text, pos):
            try:
                ic, end = _interchange(data, text, pos, count, has_control)
                count, search_from = ic.segments[-1].index, _BLANK.match(text, end).end()
                if not ic.messages:
                    raise EdifactError("the interchange contains no message (no UNH segment)", pos)
                found.append(ic)
                pos = search_from
                continue
            except EdifactError as error:
                failure = failure or error
                loose.append(("unreadable_interchange", error.message, count, pos))
                search_from = max(search_from, pos + 3)
        else:
            loose.append(("text_after_unz", f"content that is not an interchange: {text[pos:pos + 30]!r}",
                          count, pos))
        following = _FIND_START.search(text, search_from)
        pos = following.start() if following else len(text)
    if not found:
        raise failure or EdifactError("the file contains no message", 0)
    firsts = [ic.segments[0].index for ic in found]
    for code, message, segment, offset in loose:  # told to the interchange before, with a number it has
        ic = found[max(bisect_right(firsts, segment) - 1, 0)]
        segment = min(max(segment, ic.segments[0].index), ic.segments[-1].index)
        ic.problems.append(Problem(code, message, segment, offset))
    for ic in found:
        ic.problems.sort(key=lambda p: p.segment)
    return found


def _interchange(data: bytes, text: str, pos: int, count: int, has_control: bool) -> tuple[Interchange, int]:
    """Read one interchange from pos; count segments came before. Also returns where it ends."""
    early: list[Problem] = []
    pos = _BLANK.match(text, pos).end()
    if text.startswith(_BOM, pos):
        early.append(Problem("byte_order_mark", "a UTF-8 byte order mark stands here", count + 1, pos))
        pos = _BLANK.match(text, pos + 3).end()
    una = DEFAULT_UNA
    given = text.startswith("UNA", pos)
    if given:
        una = text[pos + 3:pos + 9]
        active = [c for i, c in enumerate(una) if i not in (2, 4) and not (i == 3 and c == " ")]
        if len(una) < 6 or len(set(active)) < len(active) or any(c.isalnum() or c > "\x7f" for c in active):
            raise EdifactError(f"UNA defines unusable separators {una!r}", pos)
        pos = _BLANK.match(text, pos + 9).end()
        if text[pos:pos + 3] not in ("UNB", "UNG", "UNH"):
            raise EdifactError("UNA is not followed by UNB, UNG or UNH", pos)
    lexer = _Lexer(data, text, una, early, count, has_control)
    lexer.charset(pos)
    end = lexer.run(pos)
    ic = Interchange(una, lexer.codec, lexer.segments, lexer.problems, objects=lexer.objects,
                     una_given=given)
    _check_envelope(ic)
    return ic, end


class _Lexer:
    def __init__(self, data: bytes, text: str, una: str, problems: list[Problem], count: int,
                 has_control: bool):
        self.data, self.text, self.problems = data, text, problems
        self.component, self.element, _, release, self.repetition, self.terminator = una
        self.codec, self.syntax4 = "ascii", False
        self.segments: list[RawSegment] = []
        self.objects: list[BinaryObject] = []
        separators = re.escape(self.component + self.element + self.terminator)
        escape = re.escape(release) + "(.)" if release != " " else "(?!)"
        self.escape = re.compile(escape, re.S)
        self.cut = re.compile(f"{escape}|[{separators}]", re.S)
        element = re.escape(self.element)
        self.trailer = re.compile(f"UNP{element}([^{separators}]{{0,40}}){element}"
                                  f"((?:{escape}|[^{separators}]){{0,80}})", re.S)
        self.ahead: dict[re.Pattern, tuple[int, int]] = {}
        self.unp = re.compile(f"UNP{element}")
        end = re.escape(self.terminator)
        self.unh = re.compile(rf"(?:(?<={end})|(?<={end}[\r\n])|(?<={end}\r\n))UNH{element}|{_HEADER}")
        self.count, self.has_control, self.end = count, has_control, len(text)

    def problem(self, code: str, text: str, offset: int, segment: int | None = None) -> None:
        self.problems.append(Problem(code, text, segment or self.count + 1, offset))

    def charset(self, pos: int) -> None:
        if not self.text.startswith("UNB", pos):
            self.problem("no_unb", "no UNB segment, so no charset is declared; read as ASCII", pos)
            return
        element, component = re.escape(self.element), re.escape(self.component)
        found = re.compile(f"UNB{element}([A-Z0-9]*){component}?(.?)").match(self.text, pos)
        name, version = found.groups() if found else ("", "")
        self.syntax4 = version == "4"
        if name in CHARSETS:
            self.codec = CHARSETS[name]
        else:
            self.problem("charset", f"syntax identifier {name!r} is not supported; read as ASCII", pos)

    def run(self, pos: int) -> int:
        """Read up to UNZ, the start of another interchange or the end of the file; return where that is."""
        next_part: int | None = pos
        while next_part is not None:
            next_part = self.scan(next_part)
        return self.end

    def scan(self, pos: int) -> int | None:
        """Read segments from pos. Returns where to go on after a binary object, or None at the end."""
        text, start = self.text, _BLANK.match(self.text, pos).end()
        begin, escaped = start, False
        elements: list[list[str]] = [[]]
        for m in self.cut.finditer(text, start):
            if m.end() - m.start() == 2:
                escaped = True
                continue
            mark, at = m.group(), m.start()
            if at < start:  # line breaks used as separators were already skipped
                continue
            elements[-1].append(self.value(begin, at, escaped))
            begin, escaped = m.end(), False
            if mark == self.element:
                elements.append([])
            elif mark == self.terminator:
                segment = self.add(start, at, elements)
                start = begin = _BLANK.match(text, begin).end()
                elements = [[]]
                if segment is None:
                    continue
                if segment.tag == "UNZ" or segment.tag != "UNO" and _NEW.match(text, start):
                    self.end = start
                    return None
                if segment.tag == "UNO":
                    after = self.binary_object(segment, m.end())
                    if after is not None:
                        return after
        if start < len(text):
            elements[-1].append(self.value(begin, len(text), escaped))
            self.problem("truncated", f"the file ends inside a segment: {text[start:start + 30]!r} "
                         "has no terminator", start)
            self.add(start, len(text), elements)
        return None

    def value(self, start: int, end: int, escaped: bool) -> str:
        value = self.decode(start, end)
        if self.syntax4 and self.repetition != " " and self.repetition in value:
            if self.repetition in self.escape.sub("", value):
                self.problem("repetition", f"unreleased repetition separator {self.repetition!r} "
                             "was kept as text, not split", start)
        return self.escape.sub(r"\1", value) if escaped else value

    def decode(self, start: int, end: int, report: bool = True) -> str:
        value = self.text[start:end]
        plain = value.isascii()
        if plain and not self.has_control:
            return value
        if not plain:
            value = self.data[start:end].decode(self.codec, "surrogateescape")
            bad = _BAD_BYTE.search(value)
            if bad:
                if report:
                    at = start + len(value[:bad.start()].encode(self.codec, "surrogateescape"))
                    count = len(_BAD_BYTE.findall(value))
                    byte = self.data[at]
                    guess = bytes([byte]).decode("cp1252", "replace")
                    hint = "" if guess == "\ufffd" else f" (it would be {guess!r} in Windows-1252)"
                    self.problem("undecodable", f"{count} byte(s) not valid in the declared charset "
                                 f"{self.codec}, first 0x{byte:02X}{hint}; shown as U+FFFD", at)
                value = _BAD_BYTE.sub("\ufffd", value)
        if report and (control := _CONTROL.search(value)):
            self.problem("control_character", f"control character 0x{ord(control.group()):02X} in the data",
                         start)
        return value

    def add(self, start: int, end: int, elements: list[list[str]]) -> RawSegment | None:
        if start == end:
            self.problem("empty_segment", "segment terminator without a segment", start,
                         self.count)  # numbered like the segment before it; there may be none after it
            return None
        tag = elements[0][0]
        if not _TAG.fullmatch(tag) or len(elements[0]) > 1:
            self.problem("bad_tag", f"{tag[:30]!r} is not a segment tag; often the segment before it holds "
                         "a separator that was not released", start)
        raw = self.decode(start, end, report=False)
        self.count += 1
        if _BREAK.search(raw):
            hit = next(((i, v) for i, parts in enumerate(elements) for v in parts if _BREAK.search(v)), None)
            if hit:
                self.problem("line_break", f"{tag} element {hit[0]} contains a line break: {hit[1][:40]!r}; "
                             "the file may have been wrapped at a fixed width", start, self.count)
        segment = RawSegment(self.count, start, tag, elements[1:], raw)
        self.segments.append(segment)
        return segment

    def binary_object(self, uno: RawSegment, pos: int) -> int | None:
        """Skip the object by its declared length (UNO 0810), if the UNP found there confirms it.

        A wrong length could hide an invoice. So if UNP is not there or says something else, the object ends
        at the first UNP or UNH instead, and reading goes on there. If another interchange may begin before
        that, reading goes on right after UNO. A message inside a confirmed object is not read but reported.
        """
        length, reference = part(uno, 3), part(uno, 0)
        if length.isascii() and length.isdigit() and len(length) <= 18:
            end = pos + int(length)
            found = self.trailer.match(self.text, _GAP.match(self.text, min(end, len(self.text))).end())
            said = (found[1], self.escape.sub(r"\1", found[2])) if found else None
            if said and said[0].isdigit() and int(said[0]) == int(length) and said[1] == reference:
                header = self.next(self.unh, pos)
                if header < end:
                    self.problem("message_in_object", "the object contains what looks like a message (UNH); "
                                 "it was not read", header, uno.index)
                return self.keep_object(uno, pos, end)
            why = "no UNP follows there"
            if said:
                why = f"UNP there says length {said[0]!r}, reference {said[1]!r}"
        else:
            why = "that is not a length"
        self.problem("object_length", f"UNO announces an object of {length or '?'} bytes, reference "
                     f"{reference!r}, but {why}; the object was cut at the first UNP or UNH, if any",
                     uno.offset, uno.index)
        end = min(self.next(self.unp, pos), self.next(self.unh, pos))
        return self.keep_object(uno, pos, end) if end < self.next(_FIND_NEW, pos) else None

    def keep_object(self, uno: RawSegment, pos: int, end: int) -> int:
        self.objects.append(BinaryObject(uno.index, part(uno, 0), part(uno, 1, 1), pos, self.data[pos:end]))
        return end

    def next(self, pattern: re.Pattern, pos: int) -> int:
        """Where pattern occurs next. Remembers the answer, so that many calls read the file only once."""
        asked, answer = self.ahead.get(pattern, (0, -1))
        if not asked <= pos <= answer:
            hit = pattern.search(self.text, pos)
            answer = hit.start() if hit else len(self.text)
            self.ahead[pattern] = (pos, answer)
        return answer


def part(seg: RawSegment, element: int, component: int = 0) -> str:
    parts = seg.elements[element] if element < len(seg.elements) else []
    return parts[component] if component < len(parts) else ""


def _check_envelope(ic: Interchange) -> None:
    """Find the messages; compare the counts and references of UNT, UNE and UNZ with what is there."""
    segments = ic.segments

    def problem(code: str, text: str, seg: RawSegment) -> None:
        ic.problems.append(Problem(code, text, seg.index, seg.offset))

    def compare(seg: RawSegment, count: int, unit: str, head: RawSegment | None, ref: int, also=None) -> None:
        said = part(seg, 0)
        if not (said.isascii() and said.isdigit()) or int(said[:18]) not in (count, also):
            problem("count", f"{seg.tag} says {said or 'nothing'} but there are {count} {unit}", seg)
        if head and part(seg, 1) != part(head, ref):
            problem("reference", f"{seg.tag} reference {part(seg, 1)!r} differs from {head.tag} "
                    f"reference {part(head, ref)!r}", seg)

    start: int | None = None
    group: RawSegment | None = None
    groups = units = in_group = messages = 0
    for i, seg in enumerate(segments):
        if start is not None and (seg.tag == "UNH" or seg.tag in ENVELOPE):
            ic.messages.append((start, i))
            problem("no_unt", "the message has no UNT segment", segments[i - 1])
            start = None
        if seg.tag == "UNH":
            start, units, in_group, messages = i, units + 1, in_group + 1, messages + 1
        elif seg.tag == "UNO":
            units, in_group = units + 1, in_group + 1
        elif seg.tag == "UNP" and (i == 0 or segments[i - 1].tag != "UNO"):
            problem("stray_unp", "UNP does not follow the object of a UNO segment", seg)
        elif seg.tag == "UNT" and start is not None:
            ic.messages.append((start, i + 1))
            compare(seg, i + 1 - start, "segments from UNH to UNT", segments[start], 0)
            start = None
        elif seg.tag == "UNG":
            if group:
                problem("no_une", "the functional group before this one has no UNE segment", seg)
            group, groups, in_group = seg, groups + 1, 0
        elif seg.tag == "UNE":
            compare(seg, in_group, "messages in the group", group, 4)
            group = None
        elif seg.tag == "UNZ":
            unb = segments[0] if segments[0].tag == "UNB" else None
            if groups:
                compare(seg, groups, "groups", unb, 4)
            else:   # ruling 71: the official samples leave the packages out of the count
                compare(seg, units, "messages and packages", unb, 4, also=messages)
        elif start is None and seg.tag not in ENVELOPE:
            problem("outside_message", f"segment {seg.tag!r} stands outside any message", seg)
    last = segments[-1]
    if start is not None:
        ic.messages.append((start, len(segments)))
        problem("no_unt", "the message has no UNT segment", last)
    if group:
        problem("no_une", "the functional group has no UNE segment", last)
    if segments[0].tag == "UNB" and last.tag != "UNZ":
        problem("no_unz", "the interchange has no UNZ segment; the file may be cut off", last)


def escape(text: str, una: str = DEFAULT_UNA) -> str:
    """Put the release character before every separator in a value (for test files and corrections)."""
    marks = una[0] + una[1] + una[3] + una[5] + una[4].strip()
    return re.sub(f"[{re.escape(marks)}]", lambda m: una[3] + m.group(), text)
