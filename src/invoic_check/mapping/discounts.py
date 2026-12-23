"""Discount and penalty terms coded in PAT or PYT, DTM, PCD and MOA (ruling 50)."""
from __future__ import annotations

from ..edifact.tree import Group, Segment
from ..model import Source
from . import values
from .reader import Candidate, Reader

PENALTY_OR_DISCOUNT = ("20", "22")  # 4279
_INSTALMENT = "21"
_DISCOUNT_AMOUNTS = ("52", "109", "129")  # 5025: discount, payment discount, total subject to it


def coded_terms(r: Reader) -> list[Candidate]:
    """All coded discount terms as one candidate without a target; EN 16931 has only a text for them."""
    places = [("", g) for g in r.groups("terms")]
    for line in r.groups("line"):
        places += [(f"in line {line.index}: ", g) for g in r.groups("line_terms", line)]
    sources: list[Source] = []
    said: list[str] = []
    for where, group in places:
        if segs := _segments(group):
            sources += [s for seg in segs for s in r.whole(seg)]
            said.append(where + ", ".join(filter(None, (_say(r, seg) for seg in segs))))
    if not said:
        return []
    note = (f"the discount terms are given only as codes ({'; '.join(said)}). An e-invoice carries payment "
            "terms as a text, so a person has to check them, or the supplier sends them as a text too")
    return [Candidate(None, tuple(sources), note)]


def _segments(group: Group) -> list[Segment]:
    """The segments of a payment terms group that speak of a discount or a penalty."""
    kind = group.segments[0].get("4279")
    if kind in PENALTY_OR_DISCOUNT:
        return [s for s in group.segments if s.tag in ("PAT", "PYT", "DTM", "PCD", "MOA")]
    return [s for s in group.segments
            if s.tag == "PCD" and kind != _INSTALMENT
            or s.tag == "DTM" and s.get("C507/2005") == "12"
            or s.tag == "MOA" and s.get("C516/5025") in _DISCOUNT_AMOUNTS]


def _say(r: Reader, seg: Segment) -> str:
    """One segment in words, with the code titles of the directory."""
    def title(path: str) -> str:
        return r.meaning(path, seg.first(path) or "") if seg.first(path) else ""

    if seg.tag == "PCD":
        return f"{title('C501/5245')} {seg.get('C501/5482') or '(no number)'} %"
    if seg.tag == "MOA":
        return " ".join(filter(None, (title("C516/5025"), seg.get("C516/5004") or "(no amount)",
                                      seg.get("C516/6345"))))
    if seg.tag == "DTM":
        raw = seg.get("C507/2380") or "(no date)"
        return f"{title('C507/2005')} {values.date(raw, seg.get('C507/2379'))[0] or raw}"
    prefix = "C112/" if seg.first("C112/2475", "C112/2009", "C112/2151", "C112/2152") else ""
    count = " ".join(filter(None, (seg.get(f"{prefix}2152"), title(f"{prefix}2151"), title(f"{prefix}2009"),
                                   title(f"{prefix}2475"))))
    texts = [v for path in ("C110/4276", "C019/4276") for _, v in seg.all(path)]
    return ", ".join(filter(None, (title("4279"), count, *texts)))
