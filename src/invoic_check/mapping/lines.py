"""Invoice lines (BG-25)."""
from __future__ import annotations

from ..edifact.tree import Group
from ..model import Status
from .amounts import LINE, VAT, Amounts
from .parties import coded_text
from .reader import Candidate, Reader, inexact, unclear
from .roles import CLASSIFICATIONS
from .values import country


def lines(r: Reader, amounts: Amounts) -> bool:
    """All lines. Returns whether every line states its own supply period or date."""
    groups = r.groups("line")
    if not groups:
        for term in ("BT-129", "BT-130", "BG-31/BT-153"):
            r.missing(f"BG-25[1]/{term}", "an invoice line (LIN); the invoice has none")
    periods = [_line(r, amounts, group, f"BG-25[{i}]") for i, group in enumerate(groups, 1)]
    return bool(periods) and all(periods)


def _line(r: Reader, amounts: Amounts, line: Group, path: str) -> bool:
    lin = line.segments[0]
    r.put(f"{path}/BT-126", r.each([lin], "1082"), "LIN 1082")
    r.put(f"{path}/BT-127", _notes(r, line))
    references = r.groups("line_reference", line)
    r.put(f"{path}/BT-128", r.each(r.find(references, "RFF", C506_1153="AVE"), "C506/1154"))
    _quantity(r, line, path)
    r.put_number(f"{path}/BT-131", amounts.read(r.groups("line_amount", line), "203"))
    r.put(f"{path}/BT-132", r.each(r.find(references, "RFF", C506_1153="ON"), "C506/1156"))
    r.put(f"{path}/BT-133", r.each(r.find(references, "RFF", C506_1153="AWQ"), "C506/1154"))

    dated = _period(r, line, f"{path}/BG-26")
    amounts.allowances("line_allowance", line, f"{path}/", LINE)
    _price(r, amounts, line, f"{path}/BG-29")
    tax = r.find(r.groups("line_tax", line), "TAX", **VAT)
    amounts.category(f"{path}/BG-30/BT-151", tax)
    r.put_number(f"{path}/BG-30/BT-152", r.each(tax, "C243/5278", convert=r.number))
    _item(r, line, f"{path}/BG-31")
    return dated


def _notes(r: Reader, line: Group) -> list[Candidate]:
    """All coded line texts except item attributes; BT-127 has no place for the code, so the note names it."""
    codes = {s.get("4451") for s in line.segs("FTX")} - {"ACF", None}
    return coded_text(r, [line], *sorted(codes)) if codes else []


def _period(r: Reader, line: Group, path: str) -> bool:
    """The period of a line, or its delivery date as a period of one day (ruling 55). Returns whether both
    ends are stated, clearly or not."""
    starts, ends = r.periods([line])
    day = inexact(r.dates([line], "35"), "delivery date of the line written as a period of one day")
    targets = [c.target for c in starts + ends + day]
    if day and not starts and not ends:
        starts = ends = day
    elif day and starts and ends and None not in targets:
        first, last = min(c.target for c in starts), max(c.target for c in ends)
        if any(not first <= c.target <= last for c in day):
            starts, ends = starts + day, ends + day     # the day contradicts the period
        else:
            r.warn(_beside(day, "lies inside the period of the line, which was used"))
    elif day and starts and ends:
        r.warn(_beside(day, "stands beside a period that cannot be read"))
    elif day:
        half = unclear(day, "the line has only one end of a period, and a delivery date beside it")
        starts, ends = starts or half, ends or half
    r.put_period(f"{path}/BT-134", f"{path}/BT-135", starts, ends)
    return bool(starts and ends)


def _beside(day: list[Candidate], what: str) -> str:
    return "; ".join(f"segment {c.sources[0].segment} (DTM+35): the delivery date {c.raw!r} {what}"
                     for c in day)


def _quantity(r: Reader, line: Group, path: str) -> None:
    segs = r.find([line], "QTY", C186_6063="47")
    r.put_number(f"{path}/BT-129", r.numbers(segs, "C186/6060"), "QTY+47 (invoiced quantity)")
    units = r.each(segs, "C186/6411")
    if segs and not units:  # ruling 13: never assume pieces
        r.add(f"{path}/BT-130", Status.AMBIGUOUS, None, [segs[0].source("C186/6060")],
              note=f"the quantity {segs[0].get('C186/6060') or ''!r} has no unit")
    else:
        r.put(f"{path}/BT-130", units, "C186/6411 in QTY+47")


def _price(r: Reader, amounts: Amounts, line: Group, path: str) -> None:
    groups = r.groups("line_price", line)
    net, gross = (r.find(groups, "PRI", C509_5125=code) for code in ("AAA", "AAB"))
    r.put_number(f"{path}/BT-146", r.numbers(net, "C509/5118"))
    discounts = [g for g in r.groups("line_allowance", line) if g.segments[0].get("5463") == "A"]
    inner = [a for g in discounts for a in r.groups("line_allowance_amount", g)]
    found = amounts.read(inner, "509")
    for group in discounts:
        if r.find(r.groups("line_allowance_amount", group), "MOA", C516_5025="509"):
            r.use(group.segments[0], "5463")
    r.put_number(f"{path}/BT-147", found)
    r.put_number(f"{path}/BT-148", r.numbers(gross, "C509/5118"))
    r.put_number(f"{path}/BT-149", r.each(net + gross, "C509/5284", convert=r.number))
    r.put(f"{path}/BT-150", r.each(net + gross, "C509/6411"))


def _item(r: Reader, line: Group, path: str) -> None:
    ids: dict[str, list[Candidate]] = {"BT-155": [], "BT-156": [], "BT-157": []}
    classes: dict[tuple[str, str], list[Candidate]] = {}
    for seg in line.segs("LIN") + line.segs("PIA"):
        for n, kind in seg.all("C212/7143"):
            term = {"SA": "BT-155", "IN": "BT-156", "BP": "BT-156", "SRV": "BT-157", "EN": "BT-157"}.get(kind)
            listed = kind in CLASSIFICATIONS and seg.tag == "PIA"
            if not (term or listed):
                continue
            attrs = {"scheme": "0160"} if term == "BT-157" else {"scheme": kind} if listed else {}
            because = f"scheme 0160 (GTIN) follows from the code 7143 = {kind}" if term == "BT-157" else ""
            if one := r.one(seg, "C212/7140", n=n, because=because, **attrs):
                r.used.update({(seg.index, "C212/7143", n), (seg.index, "4347", 1)})
                (ids[term] if term else classes.setdefault((kind, one.raw), [])).append(one)
    _name(r, line, path, ", ".join(dict.fromkeys(c.raw for found in ids.values() for c in found)))
    for term, found in ids.items():
        r.put(f"{path}/{term}", found)
    for i, found in enumerate(classes.values(), 1):
        r.put(f"{path}/BT-158[{i}]", found)
    r.put(f"{path}/BT-159", r.each(line.segs("ALI"), "3239", convert=country))
    for i, seg in enumerate(r.find([line], "FTX", _4451="ACF"), 1):
        r.put(f"{path}/BG-32[{i}]/BT-160", r.each([seg], "C108/4440"))
        r.put(f"{path}/BG-32[{i}]/BT-161", r.joined([seg], "C108/4440", only=range(2, 6)))


def _name(r: Reader, line: Group, path: str, numbers: str) -> None:
    """BT-153 from IMD+F, BT-154 from IMD+A. Without IMD+F the description that is there becomes the name."""
    texts: dict[str | None, list[Candidate]] = {}
    for kind in ("F", "A", "E", "B", "X", None):
        segs = [s for s in r.find([line], "IMD", _7077=(kind,)) if s.all("C273/7008")]
        plain = [s for s in segs if not s.first("C272/7081", "7081")]  # with 7081 it is a single property
        if found := r.joined(plain or segs, "C273/7008"):
            texts[kind] = found
            if kind not in ("F", "A"):
                break
        if kind == "A" and texts:
            break
    first = next(iter(texts), None)
    name = texts.pop(first, [])
    if name and first != "F":
        name = inexact(name, f"item name taken from IMD+{first or ''} because there is no IMD+F")
    r.put(f"{path}/BT-153", name, "IMD+F or another item text" +
          (f"; the item is only identified by number {numbers}" if numbers else ""))
    r.put(f"{path}/BT-154", texts.get("A", []))
