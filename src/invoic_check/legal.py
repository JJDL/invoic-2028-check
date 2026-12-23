"""Which VAT details does this invoice need, and did they survive? The table of docs/LEGAL.md as code.

ROWS is the table. Each row has one function that returns either a sentence (the detail does not apply, and
why) or a list of Need. The worst Need decides the row.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import cached_property

from .model import PASSING, Finding, LegalCheck, MappedInvoice, Source, Status, Verdict
from .wording import (
    CASH,
    EXEMPT,
    EXPORT,
    INTRA_EU,
    LAST_BUYER,
    LIMIT,
    MARGIN,
    REDUCTION,
    REVERSE,
    TRIANGLE,
    Reading,
    disturbs,
    gives_reason,
    named_details,
    names_self_billing,
    normal,
    read,
    read_code,
)

TOLERANCE = Decimal("0.02")          # ruling 12: up to here a difference is rounding
OFFICIAL_TAX_LIMIT = Decimal("1")    # BR-CO-17 and BR-S-09 accept a tax difference below 1.00
CASH_ACCOUNTING_FROM = "2028-01-01"  # § 14 Abs. 4 Satz 1 Nr. 6a UStG

SOURCES = (
    (
        "UStG § 14 Abs. 4 and § 14a: read as quoted by KoSIT/FeRD (below) and at dejure.org, state of 1"
        " January 2025."
    ),
    "UStDV §§ 31, 33, 34, 34a: gesetze-im-internet.de.",
    (
        "German finance ministry (BMF), letter of 15 October 2024, III C 2 - S 7287-a/23/10001 :007, BStBl I"
        " p. 1320, paras 33, 34, 35 and 65: EDI formats, information loss, structured part, end of the"
        " transition period."
    ),
    (
        "BMF, letter of 15 October 2026, III C 5 - S 7287-a/00019/021/017, paras 8, 17, 22 and 23: rule"
        " failures matter for VAT only where they concern a mandatory detail."
    ),
    (
        "KoSIT/FeRD, Empfehlungen zu Pflichtangaben in einer E-Rechnung, Teil I, 25 July 2025: business terms"
        " assigned to each legal detail."
    ),
)

_NUMBER = re.compile(r"-?\d+(\.\d+)?")
_AMOUNTS = frozenset("BT-92 BT-96 BT-99 BT-103 BT-107 BT-108 BT-109 BT-110 BT-116 BT-117 BT-119 BT-129 "
                     "BT-131 BT-136 BT-152".split())
_DATES = frozenset("BT-2 BT-7 BT-72 BT-73 BT-74 BT-134 BT-135".split())
_NOTES = frozenset("BT-20 BT-22 BT-127".split())
TEXTS = _NOTES | {"BT-120", "BT-153", "BT-154"}     # where a person may have written a detail in words
_NOT_TAXED = frozenset("E AE K G O Z".split())
_OWN = {"AE": REVERSE, "B": REVERSE, "K": INTRA_EU, "G": EXPORT}     # categories with a reason of their own
_REASONS = frozenset({REVERSE, INTRA_EU, EXPORT, EXEMPT, MARGIN, TRIANGLE})     # why a supply carries no tax
_SELF_BILLED = frozenset({"389", "261"})
_NAMED = {"BT-1": "BT-1", "BT-2": "BT-2", "BT-72": "BG-13/BT-72", "BT-31": "BG-4/BT-31",
          "BT-32": "BG-4/BT-32", "BT-48": "BG-7/BT-48"}     # details that a text can name, with their place
_PREPAYMENT, _CREDIT_NOTE = "386", "381"
_EU = frozenset("AT BE BG CY CZ DE DK EE EL ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK XI"
                .split())     # XI: Northern Ireland, for goods


@dataclass(frozen=True)
class Need:
    status: Status
    text: str                 # full sentence for a bookkeeper; "" when all is well
    paths: tuple[str, ...]


def _person(text: str, *paths: str) -> Need:
    return Need(Status.AMBIGUOUS, text, paths)


@dataclass(frozen=True)
class Mention:
    """A text or code that may give the reason why no tax is charged."""
    path: str
    group: str                # the line or the part of the breakdown it stands in; "" in the header
    said: Reading
    text: str = ""


@dataclass(frozen=True)
class Rate:
    """One tax rate or exemption of the invoice, and the paths that carry its figures."""
    category: str | None
    rate: Decimal | None      # None: not stated or not usable
    rate_path: str
    category_path: str
    net_path: str
    tax_path: str
    note_paths: tuple[str, str]

    @property
    def name(self) -> str:
        if self.rate is not None and self.rate != 0:
            return f"the {self.rate.normalize():f} % rate"
        if self.category:
            return f"tax category {self.category}"
        return "an unstated rate" if self.rate is None else "the 0 % rate"


class View:
    """The findings by path, with the questions the checks ask."""

    def __init__(self, inv: MappedInvoice, names: Iterable[str] = ()):
        self.document_names = tuple(names)      # what the file calls the document, beside its type
        self.by_path: dict[str, Finding] = {}
        self.groups: dict[str, set[int]] = defaultdict(set)   # "BG-25" -> numbers of the filled ones
        for f in inv.findings:
            old = self.by_path.get(f.path)
            if old is None or _RANK[_status(f)] > _RANK[_status(old)]:
                self.by_path[f.path] = f
            if _status(f) is not Status.MISSING:
                for m in re.finditer(r"\[(\d+)\]/", f.path):
                    self.groups[f.path[:m.start()]].add(int(m[1]))

        for path, sources in self.named_in_texts().items():
            self.by_path[path] = Finding(path.rsplit("/", 1)[-1], path, Status.FREE_TEXT_ONLY, None, sources,
                                         note="a text seems to name it; a person must read it")

    def named_in_texts(self) -> dict[str, list[Source]]:
        """Ruling 53: details that are not in their place, and the texts that name them."""
        out, buyer = defaultdict(list), self.value("BG-7/BT-48") or "\0"
        for path in self.texts(lambda text: True):
            f = self.by_path[path]
            for term in set().union(*(named_details(text.replace(buyer, " ")) for text in _wordings(f))):
                if self.state(_NAMED[term]) is Status.MISSING:
                    out[_NAMED[term]] += f.sources
        return out

    def state(self, path: str) -> Status:
        found = self.by_path.get(path)
        return _status(found) if found else Status.MISSING

    def unclear(self, path: str) -> bool:
        return self.state(path) not in (*PASSING, Status.MISSING)

    def value(self, path: str) -> str | None:
        return self.by_path[path].target if self.state(path) in PASSING else None

    def amount(self, path: str) -> Decimal | None:
        value = self.value(path)
        return Decimal(value) if value is not None and _NUMBER.fullmatch(value) else None

    def each(self, group: str) -> list[str]:
        """each("BG-25") -> ["BG-25[1]", "BG-25[2]"]"""
        return [f"{group}[{n}]" for n in sorted(self.groups.get(group, ()))]

    def texts(self, matches: Callable[[str], object], terms: Iterable[str] = TEXTS) -> list[str]:
        """Paths of the texts that match, whether or not the text could be placed."""
        return [path for path, f in self.by_path.items()
                if f.term in terms and any(map(matches, _wordings(f)))]

    @cached_property
    def mentions(self) -> list[Mention]:
        out = []
        for path, f in self.by_path.items():
            group = path.split("/")[0] if path.startswith(("BG-23", "BG-25")) else ""
            if f.term == "BT-121" and self.value(path):
                out.append(Mention(path, group, read_code(f.target)))
            elif f.term in _NOTES or f.term in ("BT-120", "BT-121") and _status(f) is not Status.MISSING:
                said = [read(text) for text in _wordings(f)]
                if not self.value(path):    # a text that could not be placed is never clear
                    said = [Reading(frozenset(), frozenset().union(*(s.clear | s.loose for s in said)), True)]
                out.append(Mention(path, group, said[0], _wordings(f)[0]))
        disturbed = {m.group for m in out if m.text and not m.said.clear and disturbs(m.text)}     # ruling 82
        return [replace(m, said=Reading(frozenset(), m.said.clear | m.said.loose, True))
                if m.group in disturbed else m for m in out]

    def codes(self, path: str) -> set[str | None]:
        """The code of a term, or all that the file gives if it is not clear."""
        f = self.by_path.get(path)
        return {f.target, *(s.raw for s in f.sources)} if f and self.state(path) not in PASSING \
            else {self.value(path)}

    # --- one Need from one or several paths
    def need(self, label: str, path: str) -> Need:
        status, found = self.state(path), self.by_path.get(path)
        if status in PASSING:
            return Need(status, "", (path,))
        says = {Status.MISSING: "was not found", Status.CONFLICTING: "is given with contradictory values",
                Status.AMBIGUOUS: "is not clear", Status.FREE_TEXT_ONLY: "stands only in free text"}[status]
        note = f" ({found.note.rstrip('.')})" if found and found.note else ""
        return Need(status, f"{label} {says}{note}.", (path,))

    def one_of(self, label: str, paths: Iterable[str]) -> Need:
        """Alternatives: one good value is enough, but a contradiction in any of them counts."""
        return _choose(label, [self.need(label, path) for path in paths])

    # --- tax rates
    def _rate(self, rate_path: str, category_path: str) -> tuple[Decimal | None, str | None]:
        rate, category = self.amount(rate_path), self.value(category_path)
        if self.state(rate_path) is Status.MISSING and category in _NOT_TAXED:
            rate = Decimal(0)
        return rate, category

    @cached_property
    def rated_amounts(self) -> list[tuple[int, str, Decimal | None, str | None, str, str]]:
        """Every line, allowance and charge: sign, amount path, rate, category, rate path, category path."""
        out = []
        for group, sign, amount, category, rate in (("BG-25", 1, "BT-131", "BG-30/BT-151", "BG-30/BT-152"),
                                                    ("BG-20", -1, "BT-92", "BT-95", "BT-96"),
                                                    ("BG-21", 1, "BT-99", "BT-102", "BT-103")):
            for g in self.each(group):
                paths = f"{g}/{rate}", f"{g}/{category}"
                out.append((sign, f"{g}/{amount}", *self._rate(*paths), *paths))
        return out

    @cached_property
    def rates(self) -> list[Rate]:
        """The VAT breakdown. Without one, the rates of the lines: a single rate is carried by the totals,
        with several the paths point to the breakdown that is not there. The same goes for a rate that the
        lines have and the breakdown lacks."""
        def of_group(n: int, rate: Decimal | None, category: str | None, *paths: str) -> Rate:
            g = f"BG-23[{n}]"
            return Rate(category, rate, *paths, f"{g}/BT-116", f"{g}/BT-117", (f"{g}/BT-120", f"{g}/BT-121"))

        if numbers := sorted(self.groups["BG-23"]):
            out = []
            for n in numbers:
                paths = f"BG-23[{n}]/BT-119", f"BG-23[{n}]/BT-118"
                out.append(of_group(n, *self._rate(*paths), *paths))
            for _, path, rate, category, *paths in self.rated_amounts:
                known = {r.rate for r in out}
                if rate is not None and None not in known and rate not in known and self.amount(path) != 0:
                    out.append(of_group(numbers[-1] + len(out) - len(numbers) + 1, rate, category, *paths))
            return out
        seen = {}
        for _, path, rate, category, rate_path, category_path in self.rated_amounts:
            if rate is None and category is None and not path.startswith("BG-25"):
                continue    # an allowance without a rate is no further rate
            seen.setdefault((rate, None if rate else category), (rate, category, rate_path, category_path))
        if not seen:
            seen[None] = (None, None, "BG-23[1]/BT-119", "BG-23[1]/BT-118")
        return [Rate(category, rate, rate_path, category_path,
                     "BG-22/BT-109" if len(seen) == 1 else f"BG-23[{n}]/BT-116",
                     "BG-22/BT-110" if len(seen) == 1 else f"BG-23[{n}]/BT-117",
                     (f"BG-23[{n}]/BT-120", f"BG-23[{n}]/BT-121"))
                for n, (rate, category, rate_path, category_path) in enumerate(seen.values(), 1)]

    def taxed(self, r: Rate) -> bool:
        """An unknown rate counts as taxed, and so does any rate for which tax is charged."""
        return r.rate != 0 or bool(self.amount(r.tax_path))

    @cached_property
    def untaxed(self) -> list[Rate]:
        return [r for r in self.rates if r.rate == 0]

    @cached_property
    def categories(self) -> set[str | None]:
        return {r.category for r in self.rates} | {category for *_, category, _, _ in self.rated_amounts}

    def lines_of(self, r: Rate) -> set[str]:
        return {path.split("/")[0] for _, path, rate, category, *_ in self.rated_amounts
                if path.startswith("BG-25") and rate == r.rate and category in (None, r.category)}


_RANK = {Status.ONE_TO_ONE: 0, Status.DIFFERENT_FORM: 0, Status.NOT_APPLICABLE: 0, Status.FREE_TEXT_ONLY: 1,
         Status.AMBIGUOUS: 1, Status.MISSING: 2, Status.CONFLICTING: 3}
_RESULT = (Verdict.EXTRACTABLE, Verdict.NEEDS_PERSON, Verdict.NOT_EXTRACTABLE, Verdict.NOT_EXTRACTABLE)


def _status(f: Finding) -> Status:
    """A term without a value is missing, whatever its status says; an unusable number or date is unclear."""
    if f.status not in PASSING:
        return f.status
    if f.status is Status.NOT_APPLICABLE or not (f.target or "").strip():
        return Status.MISSING
    if f.term in _AMOUNTS and not _NUMBER.fullmatch(f.target):
        return Status.AMBIGUOUS
    if f.term in _DATES:
        try:
            date.fromisoformat(f.target)
        except ValueError:
            return Status.AMBIGUOUS
    return f.status


def _wordings(f: Finding) -> tuple[str, ...]:
    raws = [s.raw for s in f.sources]
    return (f.target,) if f.target else ("".join(raws), " ".join(raws))


def _choose(label: str, options: list[Need]) -> Need:
    """The best option, unless one is contradictory. Nothing at all: missing, naming every option."""
    options = sorted(options, key=lambda n: _RANK[n.status])
    if options[-1].status is Status.CONFLICTING:
        return options[-1]
    if options[0].status is Status.MISSING:
        return Need(Status.MISSING, f"{label} was not found.", tuple(p for n in options for p in n.paths))
    return options[0]


def _all(needs: list[Need]) -> Need:
    """Several needs as one option: the worst decides."""
    worst = max(needs, key=lambda n: _RANK[n.status])
    return Need(worst.status, worst.text, tuple(p for n in needs for p in n.paths))


# --- the rows

def _party(v: View, who: str, group: str, name: str, number: str, address: str, terms: str) -> list[Need]:
    line1, line2, line3, city, code, country = (f"{group}/{address}/{t}" for t in terms.split())
    needs = [v.need(f"The {who}'s name", f"{group}/{name}")]
    lines = [p for p in (line1, line2, line3) if v.state(p) is not Status.MISSING]
    needs += [v.need(f"The {who}'s street", p) for p in lines or [line1]]
    needs += [v.need(f"The {who}'s city", city), v.need(f"The {who}'s post code", code)]
    numbers = [f.path for f in v.by_path.values() if f.term == number and v.value(f.path)]
    if numbers and all(n.status is Status.MISSING for n in needs):
        return [_person(f"The {who} is given only by a number (such as a GLN). Name and address were not "
                        "found; a person must check whether the number identifies them.",
                        *numbers, *(p for n in needs for p in n.paths), country)]
    land = v.need(f"The {who}'s country", country)
    if land.status is Status.MISSING:
        land = _person(f"The {who}'s country was not found; a person must confirm it.", *land.paths)
    return [*needs, land]


def _seller(v: View) -> list[Need]:
    return _party(v, "seller", "BG-4", "BT-27", "BT-29", "BG-5", "BT-35 BT-36 BT-162 BT-37 BT-38 BT-40")


def _buyer(v: View) -> list[Need]:
    return _party(v, "buyer", "BG-7", "BT-44", "BT-46", "BG-8", "BT-50 BT-51 BT-163 BT-52 BT-53 BT-55")


def _seller_tax_id(v: View) -> list[Need]:
    need = v.one_of("The seller's VAT ID or tax number", ("BG-4/BT-31", "BG-4/BT-32"))
    if need.status is Status.MISSING and v.value("BG-4/BT-30"):
        need = Need(need.status, f"{need.text} The company register number does not replace it.", need.paths)
    return [need]


def _quantity(v: View) -> list[Need]:
    lines = v.each("BG-25")
    if not lines:
        return [Need(Status.MISSING, "No invoice line with a quantity and a description was found.",
                     ("BG-25[1]/BT-129", "BG-25[1]/BT-130", "BG-25[1]/BG-31/BT-153"))]
    needs = []
    for g in lines:
        where = f"Line {g[6:-1]}: the"
        quantity, unit = v.need(f"{where} quantity", f"{g}/BT-129"), v.need(f"{where} unit", f"{g}/BT-130")
        if unit.status is Status.MISSING:
            unit = _person(f"{where} quantity has no unit, so it is not clear what is counted.", *unit.paths)
        item = v.need(f"{where} description", f"{g}/BG-31/BT-153")
        numbers = [p for p in (f"{g}/BG-31/BT-155", f"{g}/BG-31/BT-156", f"{g}/BG-31/BT-157") if v.value(p)]
        name = v.value(item.paths[0])
        if numbers and (item.status is Status.MISSING or name in [v.value(p) for p in numbers]):
            item = _person(f"{where} item is described only by an article number.", *item.paths, *numbers)
        needs += [quantity, unit, item]
    return needs


def _supply_date(v: View) -> list[Need] | str:
    if v.value("BT-3") == _PREPAYMENT:
        return "This is a prepayment invoice (type 386): the supply has not taken place yet."
    label = "The date or period of supply"

    def period(start: str, end: str) -> list[Need]:
        return [v.need(f"{label}: the start", start), v.need(f"{label}: the end", end)]

    options = [v.need(label, "BG-13/BT-72"), _all(period("BG-13/BG-14/BT-73", "BG-13/BG-14/BT-74"))]
    lines = [period(f"{g}/BG-26/BT-134", f"{g}/BG-26/BT-135") for g in v.each("BG-25")]
    per_line = _all([n for line in lines for n in line]) if lines else None
    if per_line and per_line.status is not Status.MISSING:
        options.append(per_line)
    need = _choose(label, options)
    if need.status is Status.MISSING and any(n.status is not Status.MISSING for line in lines for n in line):
        need = Need(need.status, f"{need.text} Only some lines have a complete period.",
                    (*need.paths, *per_line.paths))
    return [need]


def _receipt_date(v: View) -> list[Need] | str:
    if v.value("BT-3") != _PREPAYMENT:
        return "Only for prepayment invoices (type 386)."
    if v.state("BT-7") is Status.MISSING:
        return (
            "No date of receipt was found for the prepayment. The law asks for it only if the date is "
            "already known; the file cannot show that."
        )
    return [v.need("The date on which the prepayment was received", "BT-7")]


def _cash_accounting(v: View) -> list[Need] | str:
    issued = v.value("BT-2")
    if issued is None or issued >= CASH_ACCOUNTING_FROM:
        if need := _worded(v, CASH, "a cash accounting note"):
            return [need]
        if "432" in v.codes("BT-8"):    # ruling 78
            return [_person("The tax falls due on payment (date code 432), which points to cash accounting, "
                            "but no clear note on it was found. A person must ask the supplier.", "BT-8")]
    return (
        "Needed from 1 January 2028 if the supplier pays VAT on receipts (cash accounting). The file cannot "
        "show whether that is so; ask the supplier."
    )


def _currency(v: View) -> Need:
    """Ruling 74: an amount without a clear currency is no complete amount."""
    need = v.need("The currency of the amounts", "BT-5")
    return _person(need.text, *need.paths) if need.status is Status.MISSING else need


def _net_per_rate(v: View) -> list[Need]:
    needs = [_currency(v)]
    for r in v.rates:
        needs.append(v.need(f"The net amount for {r.name}", r.net_path))
        if v.each("BG-23"):
            needs.append(
                v.one_of("The rate or exemption a net amount belongs to", (r.rate_path, r.category_path))
            )
        if r.category_path.startswith("BG-23") and v.unclear(r.category_path):      # ruling 89
            needs.append(v.need("The tax category", r.category_path))
    # ruling 90: totals and line amounts are no VAT details, but an unclear one needs a person
    more = [f"BG-22/{term}" for term in ("BT-106", "BT-107", "BT-108", "BT-109", "BT-112")]
    more += [path for group in v.rated_amounts for path in (group[1], group[5])]
    needs += [_person(v.need("A figure that the net amounts are checked against", path).text, path)
              for path in dict.fromkeys(more) if v.unclear(path)]
    if not v.each("BG-23") and len(v.rates) > 1:
        needs.append(
            Need(
                Status.MISSING,
                "The lines have several tax rates, but the invoice does not split the net amount by rate."
                if len({r.rate for r in v.rates} - {None}) > 1 else
                "Some lines state no tax rate, and the invoice does not split the net amount by rate.",
                (),
            )
        )
    return needs + _net_sums(v)


def _net_sums(v: View) -> list[Need]:
    """Ruling 25: the net of a rate against its lines, allowances and charges (a contradiction decides), and
    the invoice totals against figures that otherwise agree (a person must look)."""
    out = []

    def compare(status: Status, expected: Decimal, stated: Decimal, text: str, *paths: str) -> bool:
        if abs(expected - stated) <= TOLERANCE:
            return True
        out.append(Need(status, f"{text.format(expected)} is {stated}.", paths))
        return False

    def total(expected: Decimal, term: str, text: str) -> None:
        if (stated := v.amount(f"BG-22/{term}")) is not None:
            compare(Status.AMBIGUOUS, expected, stated, text, f"BG-22/{term}")

    net, tax = v.amount("BG-22/BT-109"), v.amount("BG-22/BT-110")
    if net is not None and tax is not None:
        total(net + tax, "BT-112", "Net total and tax add up to {}, but the gross total")
    nets = [v.amount(r.net_path) for r in v.rates]
    if None not in nets:
        total(sum(nets), "BT-109", "The net amounts per rate add up to {}, but the net total")
    lines, minus, plus = (_sum(v.amount(f"{g}/{term}") for g in v.each(group))
                          for group, term in (("BG-25", "BT-131"), ("BG-20", "BT-92"), ("BG-21", "BT-99")))
    if lines is None or minus is None or plus is None or not v.each("BG-25"):
        return out      # an amount per line is no VAT detail, so its absence decides nothing here
    total(lines, "BT-106", "The lines add up to {}, but the total of the lines")
    if None in nets:
        return out
    paths = tuple(r.net_path for r in v.rates)
    stated_minus, stated_plus = v.amount("BG-22/BT-107"), v.amount("BG-22/BT-108")
    itemised = stated_minus in (None, minus) and stated_plus in (None, plus)
    amounts = [(sign * v.amount(path), rate) for sign, path, rate, *_ in v.rated_amounts]
    if all(rate is not None for _, rate in amounts) and None not in [r.rate for r in v.rates]:
        expected, stated = defaultdict(Decimal), defaultdict(Decimal)
        for amount, rate in amounts:
            expected[rate] += amount
        for r, amount in zip(v.rates, nets, strict=True):
            stated[r.rate] += amount
        differ = [rate for rate in sorted(expected.keys() | stated.keys())
                  if abs(expected[rate] - stated[rate]) > TOLERANCE]
        if itemised or not differ:
            for rate in differ:
                compare(
                    Status.CONFLICTING,
                    expected[rate],
                    stated[rate],
                    f"At {rate.normalize():f} % the lines, "
                    "allowances and charges add up to {}, but the net amount",
                    *paths,
                )
            total(minus, "BT-107", "The allowances add up to {}, but their total")
            total(plus, "BT-108", "The charges add up to {}, but their total")
            return out
    expected = lines - (minus if stated_minus is None else stated_minus) + (plus if stated_plus is None
                                                                          else stated_plus)
    compare(
        Status.CONFLICTING,
        expected,
        sum(nets),
        "Lines, allowances and charges add up to {}, but the net amount",
        *paths,
    )
    return out


def _sum(amounts: Iterable[Decimal | None]) -> Decimal | None:
    amounts = list(amounts)
    return None if None in amounts else sum(amounts, Decimal(0))


def _reductions(v: View) -> list[Need] | str:
    """Ruling 54: the amount counts, the reason is no VAT detail."""
    lines = [a for g in v.each("BG-25") for a in v.each(f"{g}/BG-27")]
    needs = [v.need(f"The amount of allowance {g[6:-1]}", f"{g}/BT-92") for g in v.each("BG-20")]
    needs += [v.need(f"The amount of an allowance in line {g[6:g.index(']')]}", f"{g}/BT-136") for g in lines]
    reasons = [f"{g}/BT-97" for g in v.each("BG-20")] + [f"{a}/BT-139" for a in lines]
    needs += [v.need("The reason", path) for path in reasons if v.value(path)]      # shown, never decisive
    found = v.texts(lambda text: REDUCTION.search(normal(text)), {"BT-20", "BT-22"})
    needs += [v.need("The text on a discount or another reduction", path) for path in found]
    if v.unclear("BT-20") and "BT-20" not in found:     # ruling 50
        needs.append(_person("The payment terms are not clear, so they may hide a discount.", "BT-20"))
    return needs or "Looked for allowances and for words such as Skonto, Rabatt or discount; not found."


def _rate_and_tax(v: View) -> list[Need] | str:
    taxed = [r for r in v.rates if v.taxed(r)]
    total = v.amount("BG-22/BT-110")
    if not taxed and not total:
        return "Looked for a tax rate above 0 % and for a tax amount; not found."
    needs = [_currency(v)]
    if not v.each("BG-23") or v.state("BG-22/BT-110") is not Status.MISSING:    # ruling 89
        needs.append(v.need("The total tax amount", "BG-22/BT-110"))
    for r in taxed:
        if r.rate is None or v.state(r.rate_path) is not Status.MISSING:    # else the category implies 0 %
            needs.append(v.need("The tax rate", r.rate_path))
        path = r.tax_path
        if len(v.rates) == 1 and v.state(path) is Status.MISSING:
            path = "BG-22/BT-110"       # one rate: the total tax is the tax of that rate
        needs.append(v.need(f"The tax amount for {r.name}", path))
        needs += _tax_sum(r, v.amount(r.net_path), v.amount(path), (r.net_path, r.rate_path, path))
    if v.each("BG-23") and total is not None:
        known = [
            v.amount(r.tax_path) if v.state(r.tax_path) is not Status.MISSING or v.taxed(r) else Decimal(0)
            for r in v.rates
        ]
        if None not in known and abs(sum(known) - total) > TOLERANCE:
            needs.append(
                Need(
                    Status.CONFLICTING,
                    f"The tax amounts per rate add up to {sum(known)}, but the total tax is {total}.",
                    (*(r.tax_path for r in v.rates), "BG-22/BT-110"),
                )
            )
    return needs


def _tax_sum(r: Rate, net: Decimal | None, tax: Decimal | None, paths: tuple[str, ...]) -> list[Need]:
    """Ruling 12: net x rate, commercially rounded, against the stated tax."""
    if r.rate is None or net is None or tax is None:
        return []
    expected = (net * r.rate / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
    difference = abs(expected - tax)
    if difference <= TOLERANCE:
        return []
    text = f"{net} at {r.rate.normalize():f} % gives {expected} tax, but the file states {tax}"
    if difference < OFFICIAL_TAX_LIMIT:
        return [_person(f"{text}. The difference may be rounding per line; a person must check.", *paths)]
    return [Need(Status.CONFLICTING, f"{text}.", paths)]


def _reason(v: View, r: Rate) -> Need:
    """The note that says why this part of the invoice carries no tax (ruling 49).

    A reason that has a category of its own in this file belongs to that category only. A note in the header
    cannot settle two parts, and a note in a line settles only its line.
    """
    own = _OWN.get(r.category)
    taken = {_OWN[c] for c in v.categories if c in _OWN} - {own}
    peers = [x for x in v.untaxed if x is not r and x.category not in _OWN] if own is None else []
    lines, noted = v.lines_of(r), {}
    good, weak, loose = [], [], []
    for m in v.mentions:
        in_breakdown = m.group.startswith("BG-23")
        if m.path not in r.note_paths if in_breakdown else m.group and m.group not in lines:
            continue
        if v.state(m.path) is Status.CONFLICTING and in_breakdown:
            return v.need("The note explaining why no tax is charged", m.path)
        clear, hints = m.said.clear - taken, m.said.loose - taken
        # a coded reason needs no special words, but nothing in it may cast doubt
        coded = (m.path.endswith("BT-120") and own in (None, EXPORT)
                 and not m.said.clear and not m.said.doubt and gives_reason(m.text))
        if coded or (own in clear if own else clear & _REASONS):
            other = {v.value(p) for x in peers for p in x.note_paths}
            if peers and (not m.group or v.value(m.path) in other):
                weak.append(m.path)
            elif m.group and not in_breakdown:
                noted[m.group] = m.path
            else:
                good.append(m.path)
        elif hints & ({own, EXEMPT, LIMIT} if own in (INTRA_EU, EXPORT) else {own, LIMIT} if own
                      else _REASONS | {LIMIT}):
            loose.append(m.path)
        elif clear & _REASONS or in_breakdown and not m.said.clear & taken:
            weak.append(m.path)
    if noted:
        (good if noted.keys() == lines else weak).extend(noted.values())
    if good and not loose:
        return Need(Status.DIFFERENT_FORM, "", tuple(good))
    if found := [*good, *weak, *loose]:
        return _person(f"A text may explain why no tax is charged for {r.name}, but it is not a clear "
                       "statement for exactly this part of the invoice. A person must read "
                       "it.", *r.note_paths, *found)
    return Need(Status.MISSING, f"No note was found that explains why no tax is charged for {r.name}.",
                r.note_paths)


def _worded(v: View, topic: str, what: str, untaxed: bool = False) -> Need | None:
    """A topic that only the texts bring up: None if none does, passed if all that do are clear."""
    found = [m for m in v.mentions if topic in m.said.clear | m.said.loose]
    if not found:
        return None
    paths = [m.path for m in found]
    if any(topic in m.said.loose for m in found):
        return _person(f"A text may be {what}, but it is not clear. A person must read it.", *paths)
    free = {g for r in v.untaxed for g in (*v.lines_of(r), r.note_paths[0].split("/")[0])}
    if untaxed and not (v.untaxed and all(not m.group or m.group in free for m in found)):
        return _person(f"A text reads like {what}, but the invoice charges tax. A person must check.", *paths)
    return Need(Status.DIFFERENT_FORM, "", tuple(paths))


def _exemption(v: View) -> list[Need] | str:
    needs = []
    for r in v.untaxed:
        if _OWN.get(r.category) is REVERSE:
            continue
        need = _reason(v, r)
        if need.status is Status.MISSING and r.category == "Z":     # ruling 42
            need = _person("The file uses the 0 % rate (category Z), and no note was found. That is right "
                           "for a supply taxed at 0 %, but an exempt supply needs a note.", *need.paths)
        needs.append(need)
    return needs or "Looked for exempt supplies and a 0 % rate outside reverse charge; not found."


def _self_billing(v: View) -> list[Need] | str:
    if v.codes("BT-3") & _SELF_BILLED:
        return [v.need("The invoice type (self-billed invoice)", "BT-3")]
    def matches(text: str) -> bool:
        return names_self_billing(text, v.value("BT-3") == _CREDIT_NOTE)

    words = v.texts(matches, _NOTES)
    if words or any(map(matches, v.document_names)):
        return [_person("The file uses a word for self-billing (such as Gutschrift), but the invoice type "
                        "does not say so. A person must check who issued the invoice.", "BT-3", *words)]
    return "Looked for invoice type 389 or 261 and for words such as Gutschrift or self-billing; not found."


def _reverse_charge(v: View) -> list[Need] | str:
    if coded := [r for r in v.rates if _OWN.get(r.category) is REVERSE]:
        return [_reason(v, r) for r in coded]
    need = _worded(v, REVERSE, "a reverse charge note", untaxed=True)
    if v.categories & {"AE", "B"}:
        text = "The lines use a reverse charge category, but the VAT breakdown does not"
        return [_person(f"{text}.", *need.paths) if need else
                Need(Status.MISSING, f"{text}, and no note was found that says the customer owes the tax.",
                     ("BG-23[1]/BT-120", "BG-23[1]/BT-121"))]
    return [need] if need else ("Looked for the reverse charge categories (AE, B) and for words such as "
                                "Steuerschuldnerschaft or reverse charge; not found.")


def _vat_ids(v: View, certain: bool) -> list[Need]:
    """Both VAT IDs. If it is not certain that the law asks for them here, a gap needs a person."""
    needs = [v.need("The seller's VAT ID", "BG-4/BT-31"), v.need("The buyer's VAT ID", "BG-7/BT-48")]
    return [n if certain or n.status is not Status.MISSING else _person(n.text, *n.paths) for n in needs]


def _crosses_border(v: View) -> bool:
    """Ruling 52: goods or services without tax go to another EU state than the seller's."""
    seller = v.value("BG-4/BG-5/BT-40")
    others = {v.value("BG-7/BG-8/BT-55"), v.value("BG-13/BG-15/BT-80")} - {None, seller}
    return bool(v.untaxed and others & _EU)


def _intra_eu(v: View) -> list[Need] | str:
    if coded := [r for r in v.rates if r.category == "K"]:
        return [*(_reason(v, r) for r in coded), *_vat_ids(v, True)]
    if "K" in v.categories:
        return [_person("The lines use the category for intra-Community supplies (K), but the VAT breakdown "
                        "does not.", "BG-23[1]/BT-118"), *_vat_ids(v, True)]
    if need := _worded(v, INTRA_EU, "a note on an intra-Community supply", untaxed=True):
        return [need, *_vat_ids(v, need.status in PASSING)]
    if _crosses_border(v) and v.state("BG-7/BT-48") not in PASSING:
        return [_person("No tax is charged and the supply goes to another EU state, but the buyer's VAT ID "
                        "was not found. "
                        "An intra-Community supply needs it; a person must check.", "BG-7/BT-48")]
    return ("Looked for category K, for words such as innergemeinschaftliche Lieferung, and for an untaxed "
            "supply to another EU state without the buyer's VAT ID; not found.")


def _margin(v: View) -> list[Need] | str:
    need = _worded(v, MARGIN, "a note on the margin scheme or on travel services")
    # ruling 96
    if need and need.status in PASSING and (v.amount("BG-22/BT-110") or any(map(v.taxed, v.rates))):
        need = _person("A text says that the margin scheme or the rule for travel services applies, but the "
                       "invoice shows tax. A person must check.", *need.paths)
    return [need] if need else ("Looked for words such as Differenzbesteuerung or Sonderregelung für "
                                "Reisebüros; not found.")


def _triangular(v: View) -> list[Need] | str:
    need = _worded(v, TRIANGLE, "a note on an intra-Community triangular transaction", untaxed=True)
    if not need:
        return "Looked for words such as Dreiecksgeschäft or triangular; not found."
    if need.status in PASSING and not _worded(v, LAST_BUYER, ""):
        need = _person("The text names a triangular transaction, but no clear statement was found that the "
                       "last buyer owes the tax.", *need.paths)
    return [need, *_vat_ids(v, need.status in PASSING)]


@dataclass(frozen=True)
class Row:
    key: str
    law: str
    title: str
    check: Callable[[View], list[Need] | str]


def _nr(number: str) -> str:
    return f"§ 14 Abs. 4 Satz 1 Nr. {number} UStG"


ROWS = (
    Row("seller_name_address", _nr("1"), "Seller's full name and address", _seller),
    Row("buyer_name_address", _nr("1"), "Buyer's full name and address", _buyer),
    Row("seller_tax_id", _nr("2"), "Seller's VAT ID or tax number", _seller_tax_id),
    Row("issue_date", _nr("3"), "Issue date", lambda v: [v.need("The issue date", "BT-2")]),
    Row("invoice_number", _nr("4"), "Invoice number", lambda v: [v.need("The invoice number", "BT-1")]),
    Row("quantity_description", _nr("5"), "Quantity and description", _quantity),
    Row("supply_date", _nr("6"), "Date or period of supply", _supply_date),
    Row("receipt_date", f"{_nr('6')}, Abs. 5 Satz 1 UStG", "Date a prepayment was received", _receipt_date),
    Row("cash_accounting", _nr("6a"), "Cash accounting note", _cash_accounting),
    Row("net_per_rate", _nr("7"), "Net amount per rate or exemption", _net_per_rate),
    Row("agreed_reductions", _nr("7"), "Agreed reductions", _reductions),
    Row("rate_and_tax", _nr("8"), "Tax rate and tax amount", _rate_and_tax),
    Row("exemption_note", _nr("8"), "Exemption note", _exemption),
    Row(
        "retention_note",
        _nr("9"),
        "Note on the duty to keep the invoice",
        lambda v: (
            "Only for work on real estate for private customers. The file cannot show whether this applies."
        ),
    ),
    Row("self_billing", _nr("10"), "Self-billed invoice (Gutschrift)", _self_billing),
    Row("reverse_charge", "§ 14a Abs. 1 und 5 UStG", "Reverse charge note", _reverse_charge),
    Row("intra_eu_supply", "§ 14a Abs. 3 UStG", "Intra-Community supply", _intra_eu),
    Row("margin_travel", "§ 14a Abs. 6 UStG", "Margin scheme or travel services note", _margin),
    Row("triangular", "§ 14a Abs. 7 UStG", "Triangular transaction note", _triangular),
)
TITLES = {row.key: row.title for row in ROWS} | {
    "invoice_written": "EN 16931 invoice can be written", "file_complete": "File is complete"}


def legal_checks(inv: MappedInvoice, names: Iterable[str] = ()) -> list[LegalCheck]:
    """One check per row of docs/LEGAL.md, in its order. names: what the file calls the document in words."""
    view = View(inv, names)
    return [_check(row, row.check(view)) for row in ROWS]


def named_in_texts(inv: MappedInvoice) -> dict[str, list[Source]]:
    return {path: f.sources for path, f in View(inv).by_path.items()
            if f.status is Status.FREE_TEXT_ONLY and f.path in _NAMED.values()}


def exempt_but_taxed(inv: MappedInvoice) -> list[Source]:
    """Ruling 92: a clear exemption text on a fully taxed invoice is worth a warning, no more."""
    v = View(inv)
    return [] if v.untaxed else [s for m in v.mentions if m.said.clear & {EXEMPT, EXPORT}
                                 for s in v.by_path[m.path].sources]


def extra_check(key: str, reason: str) -> LegalCheck:
    """Ruling 51: a doubt about the whole file. It is listed only if there is one."""
    return LegalCheck(key, "BMF letter of 15 October 2024, para. 33", True, Verdict.NEEDS_PERSON, (), reason)


def _check(row: Row, needs: list[Need] | str) -> LegalCheck:
    if isinstance(needs, str):
        return LegalCheck(row.key, row.law, False, Verdict.EXTRACTABLE, (), needs)
    rank = max(_RANK[n.status] for n in needs)
    open_ = sorted((n for n in needs if n.text), key=lambda n: -_RANK[n.status])
    texts = list(dict.fromkeys(n.text for n in open_))
    more = f" And {len(texts) - 5} more of this kind." if len(texts) > 5 else ""
    paths = tuple(dict.fromkeys(p for n in needs for p in n.paths))
    return LegalCheck(row.key, row.law, True, _RESULT[rank], paths,
                      " ".join(texts[:5]) + more or "Everything needed can be extracted.")
