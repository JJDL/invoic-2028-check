"""Totals, VAT breakdown, allowances and charges."""
from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

from ..edifact.tree import Group, Segment
from .parties import coded_text
from .reader import Candidate, Reader, inexact, unclear
from .roles import NO_TAX, RATE_KINDS, TAX_CATEGORIES

VAT = {"_5283": "7", "C241_5153": "VAT"}


def currencies(r: Reader) -> tuple[str | None, list[tuple[Segment, int]]]:
    """BT-5, and where the VAT accounting currency stands (not read yet, see Amounts._accounting)."""
    found: dict[str, list[tuple[Segment, int]]] = {"2": [], "6": []}
    for seg in r.find(r.groups("currency"), "CUX"):
        for n, use in seg.all("C504/6347"):
            if use in found and seg.get("C504/6345", n):
                found[use].append((seg, n))
    return r.put("BT-5", _codes(r, found["2"]), "CUX+2"), found["6"]


def _codes(r: Reader, places: list[tuple[Segment, int]]) -> list[Candidate]:
    r.used.update((s.index, p, n) for s, n in places for p in ("C504/6347", "C504/6343"))
    return [c for s, n in places if (c := r.one(s, "C504/6345", n=n))]


class Amounts:
    def __init__(self, r: Reader, currency: str | None):
        self.r, self.currency = r, currency

    def read(self, groups: Iterable[Group], *codes: str, currency: str | None = None,
             stated_only: bool = False) -> list[Candidate]:
        """MOA amounts with these qualifiers. One in another currency stays unread and becomes a warning."""
        currency = currency or self.currency
        out = []
        for seg in self.r.find(groups, "MOA", C516_5025=codes):
            stated = seg.get("C516/6345")
            if stated == currency or not stated_only and (stated is None or currency is None):
                attrs = {"currency": stated or currency} if stated or currency else {}
                out += self.r.numbers([seg], "C516/5004", **attrs)
                self.r.use(seg, "C516/6345")
        return out

    def totals(self, second: list[tuple[Segment, int]], taxed: bool) -> None:
        r, codes, groups = self.r, self.r.codes, self.r.groups("totals")
        for term, code in (("BT-106", "79"), ("BT-107", "260"), ("BT-108", "259"), ("BT-113", "113"),
                           ("BT-114", "366"), ("BT-115", "9")):
            r.put_number(f"BG-22/{term}", self.read(groups, code))
        r.put_number("BG-22/BT-109", *self._total(groups, "net_total"))
        tax = self.read(groups, *codes["tax_total"])
        looked = f"MOA+{'/'.join(codes['tax_total'])} after UNS in the invoice currency"
        r.put_number("BG-22/BT-110", tax, looked if taxed else "")
        r.put_number("BG-22/BT-112", self._total(groups, "gross_total")[0])
        self._accounting(groups, second)

    def _total(self, groups: list[Group], name: str) -> tuple[list[Candidate], str]:
        """Candidates and where they were looked for. Older directories lack a code that says net or gross, so
        a general one counts too (ruling 9); whether the totals add up is for legal.py to say (ruling 32).
        The number is unchanged, so it is one_to_one (rulings 5 and 39)."""
        exact, general = self.r.codes[name], self.r.codes[f"{name}_general"]
        return self.read(groups, *exact, *general), f"MOA+{'/'.join(exact + general)} after UNS"

    def _accounting(self, groups: list[Group], second: list[tuple[Segment, int]]) -> None:
        """BT-6 and BT-111 only make sense together; one without the other is left over and reported."""
        if not second:
            return
        code = second[0][0].get("C504/6345", second[0][1])
        found = self.read(groups, "2", currency=code)
        if code != self.currency:
            found += self.read(groups, *self.r.codes["tax_total"], currency=code, stated_only=True)
        if found:
            self.r.put("BT-6", _codes(self.r, second))
            self.r.put_number("BG-22/BT-111", found)

    def category(self, path: str, segs: list[Segment], looked: str = "") -> str | None:
        r, found = self.r, []
        for c in r.each(segs, "5305"):
            if c.target in RATE_KINDS:
                rate = r.one(segs[0], "C243/5278", convert=r.number)
                positive = bool(rate and rate.target and Decimal(rate.target) > 0)
                kind = RATE_KINDS[c.target]
                note = f"code {c.target} ({kind}) is category S in EN 16931" if positive else \
                    f"code {c.target} ({kind}) without a rate above zero"
                c = Candidate("S" if positive else None, c.sources, note)
            elif c.target and c.target not in TAX_CATEGORIES:
                c = Candidate(None, c.sources, f"tax category {c.target!r} has no equivalent in EN 16931")
            elif c.target and not r.directory.code("5305", c.target) and r.msg.directory != "D14B":
                note = f"tax category {c.target} is not in the code list of {r.msg.directory}"
                r.warn(f"segment {segs[0].index}: {note}; it was understood as in EN 16931")
                c = inexact([c], note)[0]
            found.append(c)
        return r.put(path, found, looked)

    def breakdown(self) -> bool:
        """BG-23. Returns whether the invoice states or may owe VAT, so that a VAT total is needed."""
        r = self.r
        groups = [g for g in r.groups("tax_summary") if r.find([g], "TAX", **VAT)]
        reasons: dict[str, bool] = {}
        for i, group in enumerate(groups or [None], 1):
            path, segs = f"BG-23[{i}]", r.find([group], "TAX", **VAT) if group else []
            where = "TAX+7+VAT after UNS"
            category = self.category(f"{path}/BT-118", segs, f"5305 in {where}")
            exempt = category in NO_TAX
            rates = r.each(segs, "C243/5278", convert=r.number)
            rate = r.put_number(f"{path}/BT-119", rates, "" if exempt else f"C243/5278 in {where}")
            taxed = not exempt and not (rate and Decimal(rate) == 0)
            place = [group] if group else []
            r.put_number(f"{path}/BT-116", self.read(place, "125"), f"MOA+125 with {where}")
            r.put_number(f"{path}/BT-117", self.read(place, "124"),
                         f"MOA+124 with {where}" if taxed else "")
            reasons[path] = taxed
        self._exemption([p for p, taxed in reasons.items() if not taxed])
        return any(reasons.values())

    def _exemption(self, paths: list[str]) -> None:
        """BT-120 and BT-121: one note in the header for all exempt parts of the breakdown."""
        if not paths:
            return  # a note without an exempt part stays unread and is reported
        r = self.r
        text = coded_text(r, [r.msg.root], "AGM")
        code = r.each(r.find([r.msg.root], "FTX", _4451="AGM"), "C107/4441")
        if len(paths) > 1:
            why = f"one exemption note, but {len(paths)} parts of the VAT breakdown without tax"
            text, code = unclear(text, why), unclear(code, why)
        for path in paths:
            r.put(f"{path}/BT-120", text, "" if code else "FTX+AGM (exemption reason)")
            r.put(f"{path}/BT-121", code)

    def allowances(self, role: str, parent: Group | None, prefix: str,
                   terms: dict[str, tuple[str, ...]]) -> None:
        """Document (BG-20, BG-21) or line level (BG-27, BG-28), depending on role and terms."""
        r, count = self.r, {"A": 0, "C": 0}
        for group in r.groups(role, parent):
            alc = group.segments[0]
            kind = alc.get("5463")
            inner = r.groups(f"{role}_amount", group)
            if kind not in terms or parent and r.find(inner, "MOA", C516_5025="509"):
                continue  # another kind is reported as left over; 509 is a price discount (BT-147)
            r.use(alc, "5463")
            count[kind] += 1
            bg, amount, base, percent, category, rate, reason, code = terms[kind]
            path, word = f"{prefix}{bg}[{count[kind]}]", "allowance" if kind == "A" else "charge"
            codes = r.codes[f"{word}_amount"]
            found = self.read(inner, *codes)
            if not found and kind == "C":  # official samples 2 and 5 do this in lines
                found = inexact(self.read(inner, "204"), "the amount is coded 204 (allowance) in a charge; "
                                                         "ALC+C decides")
            r.put_number(f"{path}/{amount}", found, f"MOA+{'/'.join(codes)} after ALC+{kind}")
            r.put_number(f"{path}/{base}", self.read(inner, "25"))
            percents = r.find(r.groups(f"{role}_percent", group), "PCD", C501_5245=r.codes[f"{word}_percent"])
            r.put_number(f"{path}/{percent}", r.numbers(percents, "C501/5482"))
            if category:
                tax = r.find(r.groups(f"{role}_tax", group), "TAX", **VAT)
                self.category(f"{path}/{category}", tax)
                r.put_number(f"{path}/{rate}", r.each(tax, "C243/5278", convert=r.number))
            r.put(f"{path}/{reason}", self._reason(alc))
            r.put(f"{path}/{code}", r.each([alc], "C552/5189" if kind == "A" else "C214/7161"))
            if kind == "A" and (charge := r.each([alc], "C214/7161")):
                r.warn(f"segment {alc.index} (ALC): the code 7161 = {charge[0].raw!r} "
                       f"({r.meaning('7161', charge[0].raw)}) comes from the list for charges; the reason "
                       "code of an allowance needs the list UNTDID 5189, so it was not translated")

    def _reason(self, alc: Segment) -> list[Candidate]:
        """C552/1230 or C214/7160; both joined if they differ (ruling 27)."""
        number, text = self.r.each([alc], "C552/1230"), self.r.joined([alc], "C214/7160")
        if not (number and text) or number[0].target == text[0].target:
            return number + text
        parts = number + text
        target = None if any(c.target is None for c in parts) else " ".join(c.target for c in parts)
        notes = "; ".join(filter(None, ("identifier 1230 and text 7160 joined", *(c.note for c in parts))))
        return [Candidate(target, tuple(s for c in parts for s in c.sources), notes, exact=False)]


DOCUMENT = {"A": ("BG-20", "BT-92", "BT-93", "BT-94", "BT-95", "BT-96", "BT-97", "BT-98"),
            "C": ("BG-21", "BT-99", "BT-100", "BT-101", "BT-102", "BT-103", "BT-104", "BT-105")}
LINE = {"A": ("BG-27", "BT-136", "BT-137", "BT-138", "", "", "BT-139", "BT-140"),
        "C": ("BG-28", "BT-141", "BT-142", "BT-143", "", "", "BT-144", "BT-145")}
