"""EDIFACT INVOIC to EN 16931 findings. See docs/MAPPING.md for the rules and docs/PATHS.md for the paths."""
from __future__ import annotations

import base64
import hashlib
import re

from ..edifact.lexer import BinaryObject, part
from ..edifact.tree import Message
from ..model import MappedInvoice, Source, Status
from .amounts import DOCUMENT, Amounts, currencies
from .lines import lines
from .parties import buyer, others, payment, seller
from .reader import Candidate, Reader, inexact, unclear
from .roles import CREDIT_OR_CORRECTION, GROUPS

SPECIFICATION = "urn:cen.eu:en16931:2017"
REFERENCES = {"BT-11": "AEP", "BT-12": "CT", "BT-13": "ON", "BT-14": "VN", "BT-15": "ALO", "BT-16": "AAK",
              "BT-17": "GC"}
_BASE64 = re.compile(rb"[A-Za-z0-9+/\s]{16,}={0,2}\s*")


def map_message(msg: Message) -> MappedInvoice:
    """Every business term found in the message, and a finding for every VAT detail that was not found.

    Statements that stand only in free text ("Steuerschuldnerschaft des Leistungsempfaengers", "Gutschrift")
    are not interpreted here. That unit can take the notes from the BG-1 findings, which hold all header texts
    with their code, and set the terms concerned to free_text_only after this function has run.
    """
    if msg.type != "INVOIC" or msg.directory not in GROUPS:
        out = MappedInvoice(msg.ref, msg.directory, warnings=[str(p) for p in msg.problems])
        out.warnings.append(f"no mapping for {msg.type} {msg.directory}; nothing was read")
        return out
    r = Reader(msg)
    kind = _document(r)
    currency, second = currencies(r)
    amounts = Amounts(r, currency)
    _notes(r)
    _references(r, kind)
    sell, buy = seller(r), buyer(r)
    payee = others(r)
    payment(r, sell, buy, payee)
    amounts.allowances("allowance", None, "", DOCUMENT)
    taxed = amounts.breakdown()
    amounts.totals(second, taxed)
    _attachments(r)
    periods = lines(r, amounts)
    _supply(r, needed=kind != "386" and not periods)
    _count(r)
    r.leftovers()
    return r.out


def _document(r: Reader) -> str | None:
    root = [r.msg.root]
    bgm = r.find(root, "BGM")
    r.put("BT-1", r.each(bgm, "C106/1004", "1004"), "BGM 1004")
    issued = r.dates(root, "137")
    if not r.find(root, "DTM", C507_2005="137"):  # ruling 77
        issued = unclear(r.dates(root, "3"), "DTM+3 is only a possible issue date; DTM+137 is missing")
    r.put("BT-2", issued, "DTM+137")
    found = r.each(bgm, "C002/1001")
    unlisted = [c for c in found if c.target and not r.directory.code("1001", c.target)]
    if unlisted:
        note, newer = r.unlisted("1001", unlisted[0].raw)
        r.warn(f"segment {unlisted[0].sources[0].segment}: document type: {note}")
        found = (inexact if newer else unclear)(found, f"document type: {note}")  # rulings 60, 58
    kind = r.put("BT-3", found, "BGM C002/1001")
    r.put("BT-7", r.dates(root, "131"))
    # DTM 3, 35 or 432 without a date is a code for when the tax falls due
    codes = [s for s in r.find(root, "DTM", C507_2005=("3", "35", "432")) if not s.get("C507/2380")]
    r.put("BT-8", r.as_in_d14b(r.each(codes, "C507/2005"), "a DTM without a date as the tax point code"))
    return kind


def _notes(r: Reader) -> None:
    """FTX: process and specification, then every note that has no term of its own becomes a BG-1."""
    root = r.msg.root
    documents = r.find([root], "FTX", _4451="DOC")
    r.put("BG-2/BT-23", r.each(documents, "C107/4441"))
    specifications = [s for s in documents if (s.get("C108/4440") or "").startswith("urn:")]
    if specifications:
        r.put("BG-2/BT-24", r.each(specifications, "C108/4440", free=False))
    else:
        r.add("BG-2/BT-24", Status.NOT_APPLICABLE, SPECIFICATION, [], added_by_tool=True,
              note="technical constant added by the tool; the message names no specification")
    count = 0
    for seg in root.segs("FTX"):
        code = seg.get("4451")
        if code in ("AAB", "AGM", "REG") or seg in specifications or not seg.all("C108/4440"):
            continue
        count += 1
        r.put(f"BG-1[{count}]/BT-21", r.each([seg], "4451"))
        text = r.joined([seg], "C108/4440")
        r.put(f"BG-1[{count}]/BT-22", inexact(text, f"text of the coded note FTX+{code}") if code else text)


def _references(r: Reader, kind: str | None) -> None:
    groups = r.groups("reference")
    for term, code in REFERENCES.items():
        found = r.each(r.find(groups, "RFF", C506_1153=code), "C506/1154")
        if term == "BT-16" and not found:  # ruling 26
            found = inexact(r.each(r.find(groups, "RFF", C506_1153="DQ"), "C506/1154"),
                            "delivery note number (RFF+DQ), there is no despatch advice (RFF+AAK)")
        r.put(term, found)
    objects = [g for g in groups if r.find([g], "RFF", C506_1153="ATS")]
    for group in objects:
        r.use(group.segments[0], "C506/1153")
    r.put("BT-18", r.each(r.find(objects, "GIR", _7297="14"), "C206/7402")
          + r.each([g.segments[0] for g in objects], "C506/1154"))
    earlier = ("OI", "IV") if kind in CREDIT_OR_CORRECTION else ("OI",)
    count = 0
    for group in groups:
        if found := r.each(r.find([group], "RFF", C506_1153=earlier), "C506/1154"):
            count += 1
            r.put(f"BG-3[{count}]/BT-25", found)
            r.put(f"BG-3[{count}]/BT-26", r.dates([group], "384", "171"))


# rulings 62 and 77: what these dates mean is near the supply, but not the same
POSSIBLE_SUPPLY = {"1": "date a service was completed", "11": "despatch date",
                   "17": "estimated delivery date", "50": "goods receipt date"}


def _possible_supply(r: Reader) -> list[Candidate]:
    said = "is given; whether the supply was made on that day is not certain"
    found = [c for code, what in POSSIBLE_SUPPLY.items()
             for c in unclear(r.dates([r.msg.root], code), f"only a {what} (DTM+{code}) {said}")]
    for code, what in (("DQ", "delivery note"), ("AAK", "despatch advice")):
        groups = [g for g in r.groups("reference") if g.segments[0].get("C506/1153") == code]
        found += unclear(r.dates(groups, "171"), f"only the date of a {what} (RFF+{code}) {said}")
    return sorted(found, key=lambda c: c.sources[0].segment)


def _compare_lines(r: Reader, day: list[Candidate], starts: list[Candidate], ends: list[Candidate]) -> None:
    """Warn if the delivery date of a line does not fit the delivery date or period in the header."""
    targets = [c.target for c in (*day, *starts, *ends)]
    if None in targets or not (day or starts and ends):
        return
    first, last = min(c.target for c in day or starts), max(c.target for c in day or ends)
    for line in r.groups("line"):
        for c in r.dates([line], "35"):
            if c.target and not first <= c.target <= last:
                says = first if first == last else f"{first} to {last}"
                r.warn(f"segment {c.sources[0].segment} (DTM+35): the delivery date of the line {c.target} "
                       f"does not fit the header, which says {says}")


def _supply(r: Reader, needed: bool) -> None:
    """BT-72 to BT-74."""
    root = [r.msg.root]
    delivered = r.dates(root, "35")
    starts, ends = r.periods(root)
    _compare_lines(r, delivered, starts, ends)
    if needed and not delivered and not (starts and ends):
        r.put("BG-13/BT-72", _possible_supply(r), "DTM+35, a period in DTM+167/168, 194/206 or 263, "
                                                  "and a period in every line")
    else:
        r.put("BG-13/BT-72", delivered)
    r.put_period("BG-13/BG-14/BT-73", "BG-13/BG-14/BT-74", starts, ends)


def _attachments(r: Reader) -> None:
    """BG-24: EFI groups, with the binary object whose UNO names the same reference."""
    count, left = 0, list(r.msg.objects)
    for group in r.groups("document"):
        count += 1
        path, efi = f"BG-24[{count}]", group.segments[0]
        reference = r.each(r.find([group], "RFF", C506_1153="ATS"), "C506/1154")
        r.put(f"{path}/BT-122", reference)
        r.put(f"{path}/BT-123", r.each([efi], "C077/7008"))
        links = r.find([group], "COM", C076_3155="AO")
        r.put(f"{path}/BT-124", r.each(links, "C076/3148"))
        name = r.one(efi, "C077/1508")
        if name and name.target is None:
            r.warn(f"segment {efi.index} (EFI): file name not used: {name.note}")
        mine = [o for o in left if reference and o.relates_to == reference[0].raw]
        left = [o for o in left if o not in mine]
        r.put(f"{path}/BT-125", [_binary(r, obj, name.target if name else None) for obj in mine])
        if name and not mine:
            r.warn(f"segment {efi.index}: EFI names the file {name.raw!r}, but no such object came with it")
    for obj in left:
        r.warn(f"segment {obj.segment}: attachment {obj.reference!r} ({obj.length} bytes, for "
               f"{obj.relates_to!r}) belongs to no EFI group and was not used")


def _binary(r: Reader, obj: BinaryObject, filename: str | None) -> Candidate:
    """The octets of an object as base64, whatever they are (ruling 47)."""
    uno = next(s for s in r.msg.interchange.segments if s.index == obj.segment)
    mime = part(uno, 2, 1)
    if mime and not mime.isprintable():
        r.warn(f"segment {obj.segment} (UNO): file type {mime!r} not used; it contains a control character")
        mime = ""
    source = Source(obj.segment, "UNO", "", "object",
                    f"{obj.length} bytes, SHA-256 {hashlib.sha256(obj.data).hexdigest()}", obj.offset)
    note = "binary object written as base64"
    if _BASE64.fullmatch(obj.data):
        note += "; its content looks like base64 text already, so the receiver may have to decode it twice"
    attrs = {k: v for k, v in (("mime", mime), ("filename", filename)) if v}
    return Candidate(base64.b64encode(obj.data).decode("ascii"), (source,), note, attrs, exact=False)


def _count(r: Reader) -> None:
    """CNT+2 only repeats the number of lines, so it is worth a warning only if it is wrong."""
    for seg in r.find([r.msg.root], "CNT", C270_6069="2"):
        if seg.get("C270/6066") == str(len(r.groups("line"))):
            r.use(seg, "C270/6066")
