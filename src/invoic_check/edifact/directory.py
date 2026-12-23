"""UN/EDIFACT directories: segment layouts, INVOIC structure and code lists, read from vendor/."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache, cached_property
from pathlib import Path

from lxml import etree

from ..paths import vendor_dir

CHECKED = ("D96A", "D01B", "D14B")  # directories whose layouts we compared; others are used with a warning

@dataclass(frozen=True)
class Element:
    """One position of a segment: a stand-alone element (parts empty) or a composite."""
    id: str
    parts: tuple[str, ...] = ()


@dataclass(frozen=True)
class Correction:
    """A composite that vendor/edifact-mapping lists wrongly, and what shows the right form."""
    directory: str
    tag: str
    faulty: Element
    correct: tuple[Element, ...]
    reason: str


_XSD = "INVOIC_D14B_ISO20625.xsd (CEN) agrees"
_LIN = Element("C829", ("1082",)), (Element("C829", ("5495", "1082")),)
_NAD = Element("C819", ("3055",)), (Element("C819", ("3229", "1131", "3055", "3228")),)
_MEA = Element("C502", ("6313", "6321")), (Element("C502", ("6313", "6321", "6155", "6154")),)
_COM = Element("C076", ("3148", "3155"))

CORRECTIONS = (
    Correction("D01B", "NAD", *_NAD, "D14B lists all four elements; " + _XSD),
    Correction("D01B", "LIN", *_LIN, "D96A lists both; D01B still has the 5495 code list; " + _XSD),
    Correction("D14B", "LIN", *_LIN, "D96A lists both; D14B still has the 5495 code list; " + _XSD),
    Correction("D01B", "MEA", *_MEA, "D96A lists all four; D01B still has the 6155 code list; " + _XSD),
    Correction("D14B", "MEA", *_MEA, "D96A lists all four; D14B still has the 6155 code list; " + _XSD),
    Correction("D14B", "COM", _COM, (_COM,) * 3, "INVOIC_D14B_ISO20625.xsd (CEN) allows C076 three times"),
)


@dataclass(frozen=True)
class SegmentDef:
    tag: str
    max: int
    required: bool


@dataclass(frozen=True)
class GroupDef:
    name: str
    max: int
    required: bool
    children: tuple[SegmentDef | GroupDef, ...]

    @property
    def tag(self) -> str:
        """The trigger segment."""
        return self.children[0].tag


Slots = dict[str, list[tuple[int, int]]]


@dataclass
class Directory:
    name: str
    root: Path
    layouts: dict[str, tuple[Element, ...]]
    invoic: GroupDef
    _slots: dict[str, Slots] = field(default_factory=dict, repr=False)

    def slots(self, tag: str) -> Slots:
        """Element path -> its places (element index, component index), in the order of the segment.

        "C212/7140" lists the element in every C212 of the segment, "C212[2]/7140" only in the second one.
        """
        if tag not in self._slots:
            found: Slots = {}
            seen: dict[str, int] = {}
            for i, element in enumerate(self.layouts.get(tag, ())):
                if not element.parts:
                    found.setdefault(element.id, []).append((i, 0))
                    continue
                seen[element.id] = nth = seen.get(element.id, 0) + 1
                for j, part in enumerate(element.parts):
                    found.setdefault(f"{element.id}/{part}", []).append((i, j))
                    found.setdefault(f"{element.id}[{nth}]/{part}", []).append((i, j))
            self._slots[tag] = found
        return self._slots[tag]

    def code(self, element: str, value: str) -> tuple[str, str] | None:
        """Title and description of a code, or None if this directory does not list it."""
        return self._codes.get((element, value))

    def has_codes(self, element: str) -> bool:
        """False for elements without a list here, such as 6345 (ISO 4217) and 3207 (ISO 3166)."""
        return element in self._coded

    @cached_property
    def _codes(self) -> dict[tuple[str, str], tuple[str, str]]:
        tree = etree.parse(self.root / "codes.xml")
        return {(e.get("id"), c.get("id")): (c.get("title", ""), c.get("desc", ""))
                for e in tree.iter("data_element") for c in e.iter("code")}

    @cached_property
    def _coded(self) -> frozenset[str]:
        return frozenset(element for element, _ in self._codes)


@cache
def _load(root: Path, name: str) -> Directory:
    folder = root / name
    if not (name.isalnum() and (folder / "messages" / "invoic.xml").is_file()):
        raise LookupError(f"no INVOIC directory {name!r}")
    # UNH, UNS, UNT ... are service segments, kept apart; version 4 only adds to version 3
    layouts = _layouts(root / "Service_V4" / "segments.xml") | _layouts(folder / "segments.xml")
    for fix in CORRECTIONS:
        if fix.directory == name:
            layout = layouts[fix.tag]
            if layout.count(fix.faulty) != 1:
                raise ValueError(f"correction {name} {fix.tag} {fix.faulty.id} no longer matches the source")
            at = layout.index(fix.faulty)
            layouts[fix.tag] = layout[:at] + fix.correct + layout[at + 1:]
    message = etree.parse(folder / "messages" / "invoic.xml").getroot()
    return Directory(name, folder, layouts, GroupDef("", 1, True, _children(message)))


def load_directory(name: str) -> Directory:
    """load_directory("D01B"). Raises LookupError if vendor/ has no INVOIC for it."""
    return _load(vendor_dir() / "edifact-mapping" / "src" / "Mapping", name)


def _layouts(path: Path) -> dict[str, tuple[Element, ...]]:
    return {s.get("id"): tuple(Element(e.get("id"), tuple(p.get("id") for p in e.iter("data_element"))
                                       if e.tag == "composite_data_element" else ())
                               for e in s.iterchildren("data_element", "composite_data_element"))
            for s in etree.parse(path).getroot().iterchildren("segment")}


def _children(node: etree._Element) -> tuple[SegmentDef | GroupDef, ...]:
    out: list[SegmentDef | GroupDef] = []
    for child in node.iterchildren("segment", "group"):
        name, limit, required = child.get("id"), int(child.get("maxrepeat")), child.get("required") == "true"
        out.append(SegmentDef(name, limit, required) if child.tag == "segment"
                   else GroupDef(name, limit, required, _children(child)))
    return tuple(out)
