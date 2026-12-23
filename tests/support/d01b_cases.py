"""Shared table runner for the acceptance tests of M1-01 to M1-05.

A case is an edited examples/d01b_good.edi with its answer key: per path the target, the status and every
place (segment number with UNB = 1 and UNA not counted, element, raw text). The runner checks the key against
the file first (with tests/support/edifact_raw.py, independent of src/), then our result against the key.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pytest
from tests.acceptance.test_m0_d01b import (
    BUYER,
    NE,
    NP,
    OK,
    SELLER,
    check,
    checks_by_key,
    edit,
    raw_segments,
    used_or_warned,
)
from tests.support import edifact_raw
from tests.support.ubl_reader import read_ubl

from invoic_check.model import Status

ONE, DIFF, MISS = Status.ONE_TO_ONE, Status.DIFFERENT_FORM, Status.MISSING
CONF, AMB, FREE, NA = Status.CONFLICTING, Status.AMBIGUOUS, Status.FREE_TEXT_ONLY, Status.NOT_APPLICABLE
UNREAD = {MISS, AMB, FREE}  # only where no ruling says which of them; the verdict is then asserted as well

BGM = "BGM+380+RE-2028-00417+9'\n"  # segment 3
D137 = "DTM+137:20280117:102'\n"  # 4
D35 = "DTM+35:20280112:102'\n"  # 5
NOTE = "FTX+AAI+++Die Ware bleibt bis zur vollständigen Bezahlung unser Eigentum.'\n"  # 7
AAK = "RFF+AAK:LS-2028-0098'\n"  # 10
SELLER_VA = "RFF+VA:DE000012342'\n"  # 13
SELLER_XA = "RFF+XA:HRB 00000 Musterstädt'\n"  # 14
SELLER_END = "COM+rechnung@musterwerk.example:EM'\n"  # 17
BUYER_VA = "RFF+VA:DE000056787'\n"  # 19
CUX = "CUX+2:EUR:4'\n"  # 21
SELLER_GROUP = (
    SELLER
    + "\nFII+RB+DE13000000000000012345:Musterwerk Büroausstattung GmbH+TESTDEFFXXX'\n"
    + SELLER_VA
    + SELLER_XA
    + "CTA+IC+:Jörg Beispielmann'\nCOM+?+49 30 23125 001:TE'\n"
    + SELLER_END
)


def after(line: str, *new: str) -> tuple[str, str]:
    return line, line + "".join(new)


@dataclass
class Case:
    id: str
    data: bytes
    expect: dict[str, tuple] = field(default_factory=dict)  # path: at(...)
    checks: dict = field(default_factory=dict)  # key: result, or (applies, result)
    verdict: object = None  # None: nothing to say; a set: no ruling decides between them
    warned: tuple[int, ...] = ()  # segments a warning must name
    attrs: dict[str, dict] = field(default_factory=dict)
    lossless: bool = True  # every value is a source or in a warning
    ubl: bool = True  # compare with the UBL file too


def at(target, status, *places) -> tuple:
    """target: text, None, or a compiled pattern where no ruling fixes the separator of joined parts.

    place: (segment, element) when the raw text is the target, else (segment, element, raw); raw None: not
    comparable (undecodable byte).
    """
    return target, status, [p if len(p) == 3 else (*p, target) for p in places]


def absent(status=NA) -> tuple:
    return at(None, status)


def joined(*parts: str) -> re.Pattern:
    return re.compile(r"[ ,;/\n-]*".join(map(re.escape, parts)))


def params(cases: list[Case]):
    assert len({c.id for c in cases}) == len(cases)
    return pytest.mark.parametrize("case", [pytest.param(c, id=c.id) for c in cases])


def run(case: Case):
    """Check one case; all deviations are listed together."""
    result, wrong = check(case.data), []
    segments = raw_segments(case.data)
    written = read_ubl(result.ubl) if case.ubl and result.ubl else None
    for path, (target, status, places) in case.expect.items():
        for number, _, raw in places:
            assert raw is None or raw in edifact_raw.components(segments[number - 1]), f"wrong key: {path}"
        f = result.invoice.at(path)
        if f is None:
            wrong.append(f"{path}: no finding")
            continue
        fits = target.fullmatch(f.target or "") if isinstance(target, re.Pattern) else f.target == target
        if not fits:
            wrong.append(f"{path}: target {f.target!r}, expected {target!r}")
        if f.status not in (status if isinstance(status, set) else {status}):
            wrong.append(f"{path}: {f.status}, expected {status}")
        if f.status is not ONE and not f.note.strip():
            wrong.append(f"{path}: no note")
        if places:
            found = {(s.segment, s.element, s.raw) for s in f.sources}
            for number, element, raw in places:
                if not any((n, e) == (number, element) and raw in (None, r) for n, e, r in found):
                    wrong.append(f"{path}: {number} {element} {raw!r} not in {sorted(found)}")
            if {n for n, _, _ in found} != {n for n, _, _ in places}:
                wrong.append(f"{path}: segments of {sorted(found)}")
        if path in case.attrs and {k: v for k, v in f.attrs.items() if k != "currency"} != case.attrs[path]:
            wrong.append(f"{path}: attributes {f.attrs}, expected {case.attrs[path]}")
        if written is not None and (written.get(path) or (None,))[0] != f.target:
            wrong.append(f"{path}: UBL has {written.get(path)}, finding {f.target!r}")
    rows = checks_by_key(result)
    for key, expected in case.checks.items():
        row = rows[key]
        if isinstance(expected, tuple) and row.applies is not expected[0]:
            wrong.append(f"check {key}: applies {row.applies}")
        if row.result is not (expected[1] if isinstance(expected, tuple) else expected):
            wrong.append(f"check {key}: {row.result}, expected {expected} ({row.reason})")
    allowed = case.verdict if isinstance(case.verdict, set) else {case.verdict}
    if case.verdict and result.verdict not in allowed:
        bad = [(k, str(c.result)) for k, c in rows.items() if c.result is not OK]
        wrong.append(f"verdict {result.verdict}, expected {case.verdict}; checks {bad}")
    for number in case.warned:
        if not any(re.search(rf"\bsegment {number}\b", w) for w in result.invoice.warnings):
            wrong.append(f"no warning names segment {number}")
    if case.lossless:
        wrong += [f"lost: {v}" for v in used_or_warned(result, case.data)]
    assert not wrong, "\n" + "\n".join(wrong)
    return result


# --- seller and buyer have the same NAD layout (segments.xml:1346-1380), so they share these cases
@dataclass
class Party:
    code: str
    segment: int
    line: str
    group: str
    address: str
    terms: dict[str, str]
    key: str
    last: str  # last line of its group: a further NAD goes after it
    next: int  # segment number of that further NAD
    gln: str
    name: str
    street: str
    city: str
    zip: str

    def nad(self, id=None, name=None, street=None, city=None, region="", zip=None, country="DE", code=None):
        """NAD: qualifier, C082, C058, C080, C059, 3164, C819, 3251, 3207; None: as in the example."""
        pick = [d if v is None else v for v, d in ((id, f"{self.gln}::9"), (name, self.name),
                (street, self.street), (city, self.city), (zip, self.zip))]
        number, name, street, city, zip = pick
        text = f"NAD+{code or self.code}+{number}++{name}+{street}+{city}+{region}+{zip}+{country}"
        return text.rstrip("+") + "'"

    def path(self, what: str) -> str:
        base = self.group if what in ("name", "trade", "id") else self.address
        return f"{base}/{self.terms[what]}"

    def keys(self, **expect) -> dict[str, tuple]:
        return {self.path(k): v for k, v in expect.items()}


SE = Party("SE", 11, SELLER, "BG-4", "BG-4/BG-5",
           dict(name="BT-27", trade="BT-28", id="BT-29[1]", street="BT-35", street2="BT-36", street3="BT-162",
                city="BT-37", zip="BT-38", region="BT-39", country="BT-40"),
           "seller_name_address", SELLER_END, 18, "2099999000014", "Musterwerk Büroausstattung GmbH",
           "Erfundene Straße 12", "Musterstädt", "00815")
BY = Party("BY", 18, BUYER, "BG-7", "BG-7/BG-8",
           dict(name="BT-44", trade="BT-45", id="BT-46", street="BT-50", street2="BT-51", street3="BT-163",
                city="BT-52", zip="BT-53", region="BT-54", country="BT-55"),
           "buyer_name_address", BUYER_VA, 20, "2099999000021", "Beispielhaus Söhne & Co. KG",
           "Phantasieallee 5", "Beispielhausen", "00711")

NAME, STREET = "C080/3036#", "C059/3042#"


def party_cases(p: Party) -> list[Case]:
    n = p.segment
    place = dict(name=NAME + "1", street=STREET + "1", city="3164", zip="3251", country="3207",
                 id="C082/3039#1")
    good = {k: at(v, ONE, (n, place[k])) for k, v in
            dict(name=p.name, street=p.street, city=p.city, zip=p.zip, country="DE", id=p.gln).items()}

    def case(id, line, expect, result, verdict=None, **more):
        """The other values of the party must stay as they are."""
        return Case(id, edit((p.line, line)), p.keys(**{**good, **expect}), {p.key: result},
                    verdict or result, **more)

    def without(what, result):  # LEGAL.md: name, street, city or post code missing NE; only the country NP
        return case(f"no {what}", p.nad(**{what: ""}), {what: absent(MISS)}, result)

    unread = {k: at(None, UNREAD) for k in ("name", "street", "city", "zip")}
    parts = ("Muster", "Vertrieb", "Nord", "Beteiligungen", "GmbH & Co. KG")
    other = p.name.replace("e", "a")
    icd = p.path("id")
    return [
        # segments.xml:1369-1371; ruling 67 for the third part. PATHS.md: the third line is BT-162 or BT-163
        case("three street parts", p.nad(street="Hof 3:Haus B:Tor 7"),
             dict(street=at("Hof 3", ONE, (n, STREET + "1")), street2=at("Haus B", ONE, (n, STREET + "2")),
                  street3=at("Tor 7", ONE, (n, STREET + "3"))), OK),
        # MAPPING.md, BT-35/36/162: part 4 is appended to part 3 with a note
        case("four street parts", p.nad(street="Hof 3:Haus B:Tor 7:Etage 9"),
             dict(street=at("Hof 3", ONE, (n, STREET + "1")), street2=at("Haus B", ONE, (n, STREET + "2")),
                  street3=at(joined("Tor 7", "Etage 9"), DIFF, (n, STREET + "3", "Tor 7"),
                             (n, STREET + "4", "Etage 9"))), OK),
        # ruling 10: before D.14B further name parts belong to the name and are no trading name
        case("two name parts", p.nad(name=":".join(parts[:2])),
             dict(name=at(joined(*parts[:2]), DIFF, (n, NAME + "1", parts[0]), (n, NAME + "2", parts[1])),
                  trade=absent()), OK),
        case("five name parts", p.nad(name=":".join(parts)),
             dict(name=at(joined(*parts), DIFF, *((n, f"{NAME}{i}", v) for i, v in enumerate(parts, 1))),
                  trade=absent()), OK),
        # ruling 4: C819 is 3229, 1131, 3055, 3228 as in D.14B; ruling 67: the region is read
        case("region", p.nad(region=":::Erfundenland"),
             dict(region=at("Erfundenland", ONE, (n, "C819/3228#1"))), OK),
        # ruling 30: optional terms that are not in the file
        case("no optional part", p.line, dict(trade=absent(), street2=absent(), street3=absent(),
                                              region=absent()), OK, attrs={icd: {"scheme": "0088"}}),
        case("no number", p.nad(id=""), dict(id=absent()), OK),
        # MAPPING.md, BT-29/46: scheme from 1131 when it is an ICD code; 3055 = 92 is none
        case("number with ICD scheme", p.nad(id="123456789:0002"),
             dict(id=at("123456789", ONE, (n, "C082/3039#1"))), OK, attrs={icd: {"scheme": "0002"}},
             lossless=False),
        case("number of the partner", p.nad(id="K-4711::92"),
             dict(id=at("K-4711", ONE, (n, "C082/3039#1"))), OK, attrs={icd: {}}),
        case("no name and no number", p.nad(id="", name=""), dict(id=absent(), name=absent(MISS)), NE),
        without("street", NE), without("city", NE), without("zip", NE), without("country", NP),
        # verdict rules and LEGAL.md: a party given only by a number needs a person
        *(case(f"only a number, agency {agency}", f"NAD+{p.code}+{number}::{agency}'",
               dict(unread, country=at(None, UNREAD), id=at(number, ONE, (n, "C082/3039#1"))), NP)
          for number, agency in ((p.gln, "9"), ("K-4711", "92"))),
        # segments.xml:1353: C058 is unstructured; nothing in it says which line is the name
        case("only unstructured lines", f"NAD+{p.code}++Muster GmbH:Hof 3:00999 Musterort'",
             dict(id=absent(), name=at(None, UNREAD, (n, "C058/3124#1", "Muster GmbH")),
                  **{k: at(None, UNREAD) for k in ("street", "city", "zip", "country")}), NP),
        # rulings 33, 38: a line break outside free text
        case("line break in the street", p.nad(street="Hof\n3"),
             dict(street=at(None, AMB, (n, STREET + "1", "Hof\n3"))), NP),
        # rulings 17, 20: UNOA does not define the byte of "ü" or "ö"
        Case("undecodable name", edit(("UNB+UNOC", "UNB+UNOA")),
             p.keys(name=at(None, AMB, (n, NAME + "1", None)), zip=good["zip"], country=good["country"]),
             {p.key: NP}, NP, lossless=False),
        # ARCHITECTURE.md: different content is conflicting, equal content one finding
        Case("two different parties", edit(after(p.last, p.nad(name=other) + "\n")),
             p.keys(name=at(None, CONF, (n, NAME + "1", p.name), (p.next, NAME + "1", other))),
             {p.key: NE}, NE),
        Case("the same party twice", edit(after(p.last, p.line + "\n")),
             p.keys(**{k: at(v[0], ONE) for k, v in good.items() if k != "id"}), {p.key: OK}, OK),
    ]
