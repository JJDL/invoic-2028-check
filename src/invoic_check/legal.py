"""Which VAT details does this invoice need, and did they survive? The table of docs/LEGAL.md as code.

ROWS is the table. Each row has one function that returns either a sentence (the detail does not apply, and
why) or a list of Need. The worst Need decides the row.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import cached_property

from .model import PASSING, Finding, LegalCheck, MappedInvoice, Status, Verdict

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
_TEXTS = frozenset("BT-20 BT-22 BT-120 BT-121 BT-127".split())
_NOT_TAXED = frozenset("E AE K G O Z".split())
_REVERSE = frozenset({"AE", "B"})
_SELF_BILLED = frozenset({"389", "261"})
_PREPAYMENT = "386"


def _law(number: str) -> str:
    """The paragraph sign does not exist in the EDIFACT character set UNOA, so "13b UStG" counts too."""
    return rf"(§+|\bpar(agra(ph|f))?\.?) ?{number}\b|\b{number}\b.{{0,30}}ustg"


_REVERSE_TEXT = rf"steuerschuldner|reverse.?charge|{_law('13 ?b')}|vatex-eu-ae|autoliquidation"
_INTRA_EU_TEXT = r"innergemeinschaftliche[nr]? lieferung|intra.?community (supply|delivery)|vatex-eu-ic"
_MARGIN_TEXT = rf"differenzbesteuer|margin scheme|sonderregelung|{_law('25( ?a)?(?! ?b)')}|vatex-eu-[dfij]\b"
_TRIANGLE_TEXT = rf"dreiecksgesch|triangular|{_law('25 ?b')}"
_EXEMPT_TEXT = (r"steuerfrei|steuerbefrei|befreit|exempt|kleinunternehmer|ausfuhr|nicht (umsatz)?steuerbar|"
                rf"\b(4|19)\b.{{0,30}}ustg|{_INTRA_EU_TEXT}|{_MARGIN_TEXT}|{_TRIANGLE_TEXT}")
_REDUCTION_TEXT = (r"skonto|rabatt|bonus|\bboni\b|nachlass|minderung|r(ü|ue)ckverg(ü|ue)tung|(?<!ohne )abzug|"
                   r"discount|rebate|allowance")
_SELF_BILLING_TEXT = r"\bgutschrift(en|s?verfahren)?\b|self.?bill"
_CASH_TEXT = r"vereinnahmte[nr]? entgelt|ist-?versteuerung|cash accounting"


@dataclass(frozen=True)
class Need:
    status: Status
    text: str                 # full sentence for a bookkeeper; "" when all is well
    paths: tuple[str, ...]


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

    def __init__(self, inv: MappedInvoice):
        self.by_path: dict[str, Finding] = {}
        self.groups: dict[str, set[int]] = defaultdict(set)   # "BG-25" -> numbers of the filled ones
        for f in inv.findings:
            old = self.by_path.get(f.path)
            if old is None or _RANK[_status(f)] > _RANK[_status(old)]:
                self.by_path[f.path] = f
            if _status(f) is not Status.MISSING:
                for m in re.finditer(r"\[(\d+)\]/", f.path):
                    self.groups[f.path[:m.start()]].add(int(m[1]))

    def state(self, path: str) -> Status:
        found = self.by_path.get(path)
        return _status(found) if found else Status.MISSING

    def value(self, path: str) -> str | None:
        return self.by_path[path].target if self.state(path) in PASSING else None

    def amount(self, path: str) -> Decimal | None:
        value = self.value(path)
        return Decimal(value) if value is not None and _NUMBER.fullmatch(value) else None

    def each(self, group: str) -> list[str]:
        """each("BG-25") -> ["BG-25[1]", "BG-25[2]"]"""
        return [f"{group}[{n}]" for n in sorted(self.groups.get(group, ()))]

    def texts(self, pattern: str, terms: Iterable[str] = _TEXTS) -> list[Finding]:
        """Text findings whose content matches, whether or not the text could be placed."""
        return [f for f in self.by_path.values() if f.term in terms and any(
            re.search(pattern, text, re.IGNORECASE) for text in _wordings(f))]

    # --- one Need from one or several paths
    def need(self, label: str, path: str) -> Need:
        status, found = self.state(path), self.by_path.get(path)
        if status in PASSING:
            return Need(status, "", (path,))
        says = {Status.MISSING: "is missing", Status.CONFLICTING: "is given with contradictory values",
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
    def reverse_texts(self) -> list[Finding]:
        return self.texts(_REVERSE_TEXT)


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
        return Need(Status.MISSING, f"{label} is missing.", tuple(p for n in options for p in n.paths))
    return options[0]


def _all(needs: list[Need]) -> Need:
    """Several needs as one option: the worst decides."""
    worst = max(needs, key=lambda n: _RANK[n.status])
    return Need(worst.status, worst.text, tuple(p for n in needs for p in n.paths))


def _text_needs(v: View, label: str, found: list[Finding]) -> list[Need]:
    return [v.need(label, f.path) for f in found]


# --- the rows

def _party(v: View, who: str, group: str, name: str, number: str, address: str, terms: str) -> list[Need]:
    line1, line2, line3, city, code, country = (f"{group}/{address}/{t}" for t in terms.split())
    needs = [v.need(f"The {who}'s name", f"{group}/{name}")]
    lines = [p for p in (line1, line2, line3) if v.state(p) is not Status.MISSING]
    needs += [v.need(f"The {who}'s street", p) for p in lines or [line1]]
    needs += [v.need(f"The {who}'s city", city), v.need(f"The {who}'s post code", code)]
    numbers = [f.path for f in v.by_path.values() if f.term == number and v.value(f.path)]
    if numbers and all(n.status is Status.MISSING for n in needs):
        return [
            Need(
                Status.AMBIGUOUS,
                f"The {who} is given only by a number (such as a GLN). Name and address are "
                "not in the file; a person must check whether the number identifies them.",
                (*numbers, *(p for n in needs for p in n.paths)),
            )
        ]
    land = v.need(f"The {who}'s country", country)
    if land.status is Status.MISSING:
        land = Need(
            Status.AMBIGUOUS, f"The {who}'s country is not stated; a person must confirm it.", land.paths
        )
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
        return [Need(Status.MISSING, "The invoice has no line with a quantity and a description.",
                     ("BG-25[1]/BT-129", "BG-25[1]/BT-130", "BG-25[1]/BG-31/BT-153"))]
    needs = []
    for g in lines:
        where = f"Line {g[6:-1]}: the"
        quantity, unit = v.need(f"{where} quantity", f"{g}/BT-129"), v.need(f"{where} unit", f"{g}/BT-130")
        if unit.status is Status.MISSING:
            unit = Need(
                Status.AMBIGUOUS,
                f"{where} quantity has no unit, so it is not clear what is counted.",
                unit.paths,
            )
        item = v.need(f"{where} description", f"{g}/BG-31/BT-153")
        numbers = [p for p in (f"{g}/BG-31/BT-155", f"{g}/BG-31/BT-156", f"{g}/BG-31/BT-157") if v.value(p)]
        name = v.value(item.paths[0])
        if numbers and (item.status is Status.MISSING or name in [v.value(p) for p in numbers]):
            item = Need(Status.AMBIGUOUS, f"{where} item is described only by an article number.",
                        (*item.paths, *numbers))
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
        need = Need(need.status, f"{need.text} Only some lines have a complete period.", need.paths)
    return [need]


def _receipt_date(v: View) -> list[Need] | str:
    if v.value("BT-3") != _PREPAYMENT:
        return "Only for prepayment invoices (type 386)."
    if v.state("BT-7") is Status.MISSING:
        return (
            "The file states no date of receipt for the prepayment. The law asks for it only if the date is "
            "already known; the file cannot show that."
        )
    return [v.need("The date on which the prepayment was received", "BT-7")]


def _cash_accounting(v: View) -> list[Need] | str:
    found, issued = v.texts(_CASH_TEXT), v.value("BT-2")
    if found and issued and issued >= CASH_ACCOUNTING_FROM:
        return _text_needs(v, "The cash accounting note", found)
    return (
        "Needed from 1 January 2028 if the supplier pays VAT on receipts (cash accounting). The file cannot "
        "show whether that is so; ask the supplier."
    )


def _net_per_rate(v: View) -> list[Need]:
    needs = []
    for r in v.rates:
        needs.append(v.need(f"The net amount for {r.name}", r.net_path))
        if v.each("BG-23"):
            needs.append(
                v.one_of("The rate or exemption a net amount belongs to", (r.rate_path, r.category_path))
            )
    if not v.each("BG-23") and len(v.rates) > 1:
        needs.append(
            Need(
                Status.MISSING,
                "The lines have several tax rates, but the invoice does not split the net amount by rate.",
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
    needs = []
    line_groups = [a for g in v.each("BG-25") for a in v.each(f"{g}/BG-27")]
    for g, amount, reason, code in ([(g, "BT-92", "BT-97", "BT-98") for g in v.each("BG-20")]
                                    + [(g, "BT-136", "BT-139", "BT-140") for g in line_groups]):
        where = f"Reduction {g}: the"
        needs += [v.need(f"{where} amount", f"{g}/{amount}"),
                  v.one_of(f"{where} reason", (f"{g}/{reason}", f"{g}/{code}"))]
    needs += _text_needs(v, "The payment terms with a discount", v.texts(_REDUCTION_TEXT + "|%", {"BT-20"}))
    needs += _text_needs(v, "The note on a reduction", v.texts(_REDUCTION_TEXT, {"BT-22"}))
    return needs or "The file contains no allowance, no discount terms and no note on a reduction."


def _rate_and_tax(v: View) -> list[Need] | str:
    taxed = [r for r in v.rates if v.taxed(r)]
    total = v.amount("BG-22/BT-110")
    if not taxed and not total:
        return "The file shows no supply with a tax rate above 0 %."
    needs = [v.need("The total tax amount", "BG-22/BT-110")]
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
                    Status.AMBIGUOUS,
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
        return [
            Need(
                Status.AMBIGUOUS,
                f"{text}. The difference may be rounding per line; a person must check.",
                paths,
            )
        ]
    return [Need(Status.CONFLICTING, f"{text}.", paths)]


def _exemption(v: View) -> list[Need] | str:
    # before D.14B reverse charge has no category of its own, so a text about it settles a plain 0 % rate
    exempt = [r for r in v.rates if r.rate == 0 and r.category not in _REVERSE
              and (r.category in {"K", "G"} or not v.reverse_texts)]
    if not exempt:
        return "The file shows no exempt supply and no 0 % rate outside reverse charge."
    notes = _text_needs(v, "The exemption note", v.texts(_EXEMPT_TEXT, {"BT-22", "BT-127"}))
    needs = []
    for r in exempt:
        need = _choose("The note explaining why no tax is charged", [v.need("The exemption note", p)
                                                                      for p in r.note_paths] + notes)
        if need.status is Status.MISSING and r.category == "Z":
            need = Need(
                Status.AMBIGUOUS,
                "The file uses the 0 % rate (category Z) without a note. That is right for a "
                "supply taxed at 0 % (§ 12 Abs. 3 UStG), but an exempt supply needs a note.",
                need.paths,
            )
        needs.append(need)
    return needs


def _self_billing(v: View) -> list[Need] | str:
    found = v.by_path.get("BT-3")
    codes = {found.target, *(s.raw for s in found.sources)} if found and v.state("BT-3") not in PASSING \
        else {v.value("BT-3")}
    if codes & _SELF_BILLED:
        return [v.need("The invoice type (self-billed invoice)", "BT-3")]
    words = v.texts(_SELF_BILLING_TEXT)
    if words:
        return [
            Need(
                Status.AMBIGUOUS,
                "The text mentions a self-billed invoice (Gutschrift), but the invoice type "
                "does not say so. A person must check who issued the invoice.",
                ("BT-3", *(f.path for f in words)),
            )
        ]
    return "The invoice type is not self-billing (389 or 261) and no text says Gutschrift."


def _reverse_charge(v: View) -> list[Need] | str:
    coded = [r for r in v.rates if r.category in _REVERSE]
    by_line = any(category in _REVERSE for _, _, _, category, *_ in v.rated_amounts)
    if not (coded or by_line or v.reverse_texts):
        return "No reverse charge category and no text about reverse charge in the file."
    label = "The reverse charge note (Steuerschuldnerschaft des Leistungsempfängers)"
    notes = [f.path for f in v.reverse_texts]
    other = [p for r in coded for p in r.note_paths if v.state(p) is not Status.MISSING and p not in notes]
    if not notes and any(v.value(p) for p in other):
        return [
            Need(
                Status.AMBIGUOUS,
                "The reason for charging no tax does not clearly say that the customer owes the tax.",
                tuple(other),
            )
        ]
    return [v.one_of(label, notes + other or ["BG-23[1]/BT-120", "BG-23[1]/BT-121"])]


def _with_vat_ids(v: View, note: Need) -> list[Need]:
    return [note, v.need("The seller's VAT ID", "BG-4/BT-31"), v.need("The buyer's VAT ID", "BG-7/BT-48")]


def _intra_eu(v: View) -> list[Need] | str:
    coded, found = [r for r in v.rates if r.category == "K"], v.texts(_INTRA_EU_TEXT)
    if not (coded or found or any(category == "K" for _, _, _, category, *_ in v.rated_amounts)):
        return "No category or text for an intra-Community supply in the file."
    paths = [f.path for f in found] + [p for r in coded for p in r.note_paths]
    return _with_vat_ids(v, v.one_of("The note on the exempt intra-Community supply",
                                     dict.fromkeys(paths or ["BG-23[1]/BT-120", "BG-23[1]/BT-121"])))


def _margin(v: View) -> list[Need] | str:
    return _text_needs(v, "The margin scheme or travel services note", v.texts(_MARGIN_TEXT)) \
        or "No text about the margin scheme or travel services in the file."


def _triangular(v: View) -> list[Need] | str:
    found = v.texts(_TRIANGLE_TEXT)
    if not found:
        return "No text about an intra-Community triangular transaction in the file."
    return _with_vat_ids(v, v.one_of("The triangular transaction note", [f.path for f in found]))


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
TITLES = {row.key: row.title for row in ROWS}


def legal_checks(inv: MappedInvoice) -> list[LegalCheck]:
    """One check per row of docs/LEGAL.md, in its order."""
    view = View(inv)
    return [_check(row, row.check(view)) for row in ROWS]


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
