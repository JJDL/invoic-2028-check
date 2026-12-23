"""M1-05: date of supply, periods and tax point in D.01B (BT-72, BG-14, BG-26, BT-7, BT-8).

Qualifiers in codes.xml below vendor/edifact-mapping/src/Mapping/D01B: 35 line 1909, 1 line 1885, 11 line
1895,
17 line 1901, 50 line 1924, 69 line 1943, 131 line 2005, 167/168 lines 2041-2042, 171 line 2045, 194/206 lines
2068 and 2080, 263 line 2137, 3 line 1887, 432 line 2306; format 718 line 2823.
Catches: another date taken for the supply date, start and end swapped, a period on some lines that passes.
"""

import re

import pytest
from tests.acceptance.test_verdict_unsafe import ftx, recount, swap
from tests.support.d01b_cases import (
    AAK,
    AMB,
    CONF,
    D35,
    D137,
    DIFF,
    FREE,
    MISS,
    NE,
    NOTE,
    NP,
    OK,
    Case,
    absent,
    after,
    at,
    edit,
    params,
    run,
)
from tests.support.ubl_reader import read_ubl

DATE, TEXT = "C507/2380#1", "C108/4440#1"
DAY, START, END = "BG-13/BT-72", "BG-13/BG-14/BT-73", "BG-13/BG-14/BT-74"
POINT, CODE = "BT-7", "BT-8"
JANUARY = "263:2028010120280131:718"


def dtm(*values: str) -> str:
    return "".join(f"DTM+{v}'\n" for v in values)


def header(*values: str) -> bytes:
    """These DTM in place of the delivery date (segment 5)."""
    return edit((D35, dtm(*values)))


def supply(id, data, expect, result, **kw):
    return Case(id, data, expect, {"supply_date": (True, result)}, result, **kw)


# --- BT-72
@params([
    supply("minute", header("35:202801122359:203"), {DAY: at("2028-01-12", DIFF, (5, DATE, "202801122359")),
                                                    START: absent(), END: absent()}, OK),
    supply("missing", header(), {DAY: absent(MISS)}, NE),
    supply("empty", header("35::102"), {DAY: absent(MISS)}, NE),
    supply("two dates", header("35:20280112:102", "35:20280113:102"),
           {DAY: at(None, CONF, (5, DATE, "20280112"), (6, DATE, "20280113"))}, NE),
    supply("same date twice", header("35:20280112:102", "35:280112:101"),
           {DAY: at("2028-01-12", DIFF, (5, DATE, "20280112"), (6, DATE, "280112"))}, OK),
    # MAPPING.md, BT-2: formats that name no day are ambiguous
    supply("a month", header("35:202801:610"), {DAY: at(None, AMB, (5, DATE, "202801"))}, NP),
    # ruling 62, and LEGAL.md for the despatch date
    *(supply(f"only {code}", header(f"{code}:20280111:102"), {DAY: at(None, AMB, (5, DATE, "20280111"))}, NP)
      for code in ("1", "11", "17", "50")),
    supply("despatch and receipt", header("11:20280111:102", "50:20280112:102"),
           {DAY: at(None, AMB, (5, DATE, "20280111"), (6, DATE, "20280112"))}, NP),
    *(supply(f"35 beside {code}", header("35:20280112:102", f"{code}:20280111:102"),
             {DAY: at("2028-01-12", DIFF, (5, DATE, "20280112"))}, OK, warned=(6,))
      for code in ("1", "11", "17", "50")),
    # rulings 62 and 77: date of a delivery note (RFF+DQ, codes.xml:1471) or despatch advice (AAK, line 863),
    # not that of the order (segment 8)
    *(supply(f"only under RFF {code}",
             edit((D35, ""), (AAK, f"RFF+{code}:LS-1'\n" + dtm("171:20280111:102"))),
             {DAY: at(None, AMB, (10, DATE, "20280111"))}, NP) for code in ("DQ", "AAK")),
    supply("35 beside the despatch advice", edit(after(AAK, dtm("171:20280111:102"))),
           {DAY: at("2028-01-12", DIFF, (5, DATE, "20280112"))}, OK, warned=(11,)),
    # no ruling lets a promised date stand for the supply
    supply("only a promised date", header("69:20280111:102"), {DAY: absent(MISS)}, NE, warned=(5,)),
    # ruling 53; without the date the first note is segment 6
    supply("only in a text", edit((D35, ""), after(NOTE, ftx("Lieferdatum: 12.01.2028"))),
           {DAY: at(None, FREE, (7, TEXT, "Lieferdatum: 12.01.2028"))}, NP),
])
def test_delivery_date(case):
    run(case)


def test_a_misplaced_delivery_date_does_not_pass():
    """Rulings 18 and 33: after UNS it fits nowhere. UNS is segment 50 without the first DTM, the date 51."""
    data = edit((D35, ""), ("UNS+S'\n", "UNS+S'\n" + D35))
    run(Case("x", data, {DAY: at(None, {AMB, MISS})}, verdict={NE, NP}))


# --- BG-14
FROM = at("2028-01-01", DIFF, (5, DATE, "20280101"))
TO = at("2028-01-31", DIFF, (6, DATE, "20280131"))


@params([
    # verdict rules: the delivery date is then an alternative that is absent
    *(supply(f"{a}/{b}", header(f"{a}:20280101:102", f"{b}:20280131:102"),
             {DAY: absent(), START: FROM, END: TO},
             OK) for a, b in (("167", "168"), ("194", "206"))),
    supply("end first", header("168:20280131:102", "167:20280101:102"),
           {START: at("2028-01-01", DIFF, (6, DATE, "20280101")),
            END: at("2028-01-31", DIFF, (5, DATE, "20280131"))}, OK),
    supply("263", header(JANUARY), {DAY: absent(), START: at("2028-01-01", DIFF, (5, DATE, JANUARY[4:20])),
                                    END: at("2028-01-31", DIFF, (5, DATE, JANUARY[4:20]))}, OK),
    supply("263 and equal dates", header(JANUARY, "167:20280101:102", "168:20280131:102"),
           {START: at("2028-01-01", DIFF, (5, DATE, JANUARY[4:20]), (6, DATE, "20280101")),
            END: at("2028-01-31", DIFF, (5, DATE, JANUARY[4:20]), (7, DATE, "20280131"))}, OK),
    supply("two starts", header("167:20280101:102", "168:20280131:102", "194:20280102:102"),
           {START: at(None, CONF, (5, DATE, "20280101"), (7, DATE, "20280102")), END: TO}, NE),
    # LEGAL.md: BT-73 and BT-74 together
    supply("no end", header("167:20280101:102"), {START: FROM, END: absent(MISS)}, NE),
    supply("no start", header("168:20280131:102"),
           {START: absent(MISS), END: at("2028-01-31", DIFF, (5, DATE, "20280131"))}, NE),
    supply("a month", header("167:202801:610", "168:20280131:102"),
           {START: at(None, AMB, (5, DATE, "202801")), END: TO}, NP),
    supply("one day", header("167:20280131:102", "168:20280131:102"),
           {START: at("2028-01-31", DIFF, (5, DATE, "20280131")), END: TO}, OK),
    # ruling 77. Each term may cite both dates, so the places are not compared
    supply("ends before it starts", header("167:20280131:102", "168:20280101:102"),
           {START: absent(CONF), END: absent(CONF)}, NE),
    supply("263 ends before it starts", header("263:2028013120280101:718"),
           {t: at(None, CONF, (5, DATE, "2028013120280101")) for t in (START, END)}, NE),
    supply("beside the date", header("35:20280112:102", "167:20280101:102", "168:20280131:102"),
           {DAY: at("2028-01-12", DIFF, (5, DATE, "20280112")),
            START: at("2028-01-01", DIFF, (6, DATE, "20280101")),
            END: at("2028-01-31", DIFF, (7, DATE, "20280131"))}, OK),
])
def test_invoicing_period(case):
    run(case)


# --- BG-26. Without DTM+35 the QTY of the lines are segments 31, 38 and 45; every new DTM moves the later
# ones.
def lines(*per_line: tuple[str, ...]) -> bytes:
    text = swap(edit().decode("latin-1"), (D35, ""))
    new = iter(per_line)
    return recount(re.sub(r"QTY\+47:[^']*'\n", lambda m: m[0] + dtm(*next(new)), text))


def line(n: int, term: str) -> str:
    return f"BG-25[{n}]/BG-26/{term}"


def pair(a: str, b: str, n: int) -> tuple[str, str]:
    return f"{a}:2028010{n}:102", f"{b}:2028011{n}:102"


@params([
    *(supply(f"{a}/{b} on every line", lines(*(pair(a, b, n) for n in (1, 2, 3))),
             {line(n, t): at(f"2028-01-{k}{n}", DIFF, (s + i, DATE, f"202801{k}{n}"))
              for n, s in ((1, 32), (2, 41), (3, 50)) for i,
              (t, k) in enumerate((("BT-134", 0), ("BT-135", 1)))},
             OK) for a, b in (("167", "168"), ("194", "206"))),
    supply("263 on every line", lines(*[(JANUARY,)] * 3),
           {line(n, t): at(day, DIFF, (s, DATE, JANUARY[4:20])) for n, s in ((1, 32), (2, 40), (3, 48))
            for t, day in (("BT-134", "2028-01-01"), ("BT-135", "2028-01-31"))}, OK),
    # LEGAL.md: on every line
    supply("not on line 2", lines(pair("167", "168", 1), (), pair("167", "168", 3)),
           {line(1, "BT-134"): at("2028-01-01", DIFF, (32, DATE, "20280101")),
            line(3, "BT-135"): at("2028-01-13", DIFF, (49, DATE, "20280113"))}, NE),
    supply("no end on line 3", lines(pair("167", "168", 1), pair("167", "168", 2), ("167:20280103:102",)),
           {line(3, "BT-134"): at("2028-01-03", DIFF, (50, DATE, "20280103")),
            line(3, "BT-135"): absent(MISS)}, NE),
    # ruling 55: DTM 35 is a period of one day; two different days contradict each other
    supply("two dates on line 1", lines(("35:20280111:102", "35:20280112:102"), *[("35:20280112:102",)] * 2),
           {line(1, "BT-134"): at(None, CONF, (32, DATE, "20280111"), (33, DATE, "20280112")),
            line(2, "BT-135"): at("2028-01-12", DIFF, (41, DATE, "20280112"))}, NE),
    # ruling 77
    supply("line 1 ends before it starts",
           lines(("167:20280112:102", "168:20280111:102"), *[("35:20280112:102",)] * 2),
           {line(1, "BT-134"): absent(CONF), line(1, "BT-135"): absent(CONF)}, NE),
    supply("a month on line 1", lines(("35:202801:610",), *[("35:20280112:102",)] * 2),
           {line(1, "BT-134"): at(None, AMB, (32, DATE, "202801"))}, NP),
    Case("none, but a date in the header", edit(), {line(1, "BT-134"): absent(), line(1, "BT-135"): absent()},
         {"supply_date": OK}, OK),
])
def test_line_period(case):
    run(case)


# --- BT-7; receipt_date in LEGAL.md: a prepayment invoice (386) with a stated receipt date
@params([
    Case("none", edit(), {POINT: absent(), CODE: absent()}, {"receipt_date": (False, OK)}, OK),
    Case("given", edit(after(D137, dtm("131:20280116:102"))), {
        POINT: at("2028-01-16", DIFF, (5, DATE, "20280116")),
        "BT-2": at("2028-01-17", DIFF, (4, DATE, "20280117")),
        DAY: at("2028-01-12", DIFF, (6, DATE, "20280112"))}, {"receipt_date": (False, OK)}, OK),
    Case("two", edit(after(D137, dtm("131:20280116:102", "131:20280115:102"))),
         {POINT: at(None, CONF, (5, DATE, "20280116"), (6, DATE, "20280115"))}),
    Case("a month", edit(after(D137, dtm("131:202801:610"))), {POINT: at(None, AMB, (5, DATE, "202801"))}),
])
def test_tax_point_date(case):
    run(case)


def prepaid(*values: str) -> bytes:
    return edit(("BGM+380+", "BGM+386+"), (D35, dtm(*values)))


@params([
    Case("no date", prepaid(), {DAY: absent()}, {"supply_date": (False, OK), "receipt_date": (False, OK)},
         OK),
    Case("receipt date", prepaid("131:20280110:102"), {POINT: at("2028-01-10", DIFF, (5, DATE, "20280110"))},
         {"supply_date": (False, OK), "receipt_date": (True, OK)}, OK),
    Case("two receipt dates", prepaid("131:20280110:102", "131:20280111:102"),
         {POINT: at(None, CONF, (5, DATE, "20280110"), (6, DATE, "20280111"))},
         {"receipt_date": (True, NE)}, NE),
    Case("receipt month", prepaid("131:202801:610"), {POINT: at(None, AMB, (5, DATE, "202801"))},
         {"receipt_date": (True, NP)}, NP),
])
def test_prepayment_invoice(case):
    run(case)


# --- BT-8: a DTM without a date is a convention of the D.14B binding (EN16931-EDIFACT-syntax.sch:30, 36), so
# ruling 60: different_form with a warning. Codes in UBL: 3, 35, 432 (EN16931-UBL-codes.sch:38, BR-CL-06).
@pytest.mark.parametrize("code", ["3", "35", "432"])
def test_tax_point_code(code):
    data = edit(after(D137, dtm(code)))
    result = run(Case(code, data, {CODE: at(code, DIFF, (5, "C507/2005#1")),
                                   DAY: at("2028-01-12", DIFF, (6, DATE, "20280112"))},
                      {"cash_accounting": (code == "432", NP if code == "432" else OK)},
                      NP if code == "432" else OK, warned=(5,)))  # ruling 78 for 432
    assert read_ubl(result.ubl)[CODE][0] == code


@params([
    # the qualifier without a date is no delivery date
    supply("35 without a date only", header("35"),
           {DAY: absent(MISS), CODE: at("35", DIFF, (5, "C507/2005#1"))},
           NE),
    Case("two codes", edit(after(D137, dtm("3", "432"))),
         {CODE: at(None, CONF, (5, "C507/2005#1", "3"), (6, "C507/2005#1", "432"))}),
])
def test_tax_point_code_unclear(case):
    run(case)


# --- § 14(4) no. 6a UStG, LEGAL.md cash_accounting: from 1 January 2028, if the file says so (rulings 49, 78)
RECEIPTS = ftx("Versteuerung nach vereinnahmten Entgelten")


@params([
    Case("2028", edit(after(NOTE, RECEIPTS)), checks={"cash_accounting": (True, OK)}, verdict=OK),
    Case("2027", edit(after(NOTE, RECEIPTS), (D137, dtm("137:20271231:102")), (D35, dtm("35:20271220:102"))),
         checks={"cash_accounting": (False, OK)}, verdict=OK),
    *(Case(f"unclear: {text}", edit(after(NOTE, ftx(text))), checks={"cash_accounting": (True, NP)},
           verdict=NP)
      for text in ("Keine Versteuerung nach vereinnahmten Entgelten",
                   "Versteuerung nach vereinnahmten Entgelten erst ab 2029")),
    Case("432 with the note", edit(after(D137, dtm("432")), after(NOTE, RECEIPTS)),
         {CODE: at("432", DIFF, (5, "C507/2005#1"))}, {"cash_accounting": (True, OK)}, OK),
    *(Case(f"432 on {day}", edit((D137, dtm(f"137:{day}:102", "432")), (D35, dtm("35:20271220:102"))),
           {CODE: at("432", DIFF, (5, "C507/2005#1"))}, {"cash_accounting": (applies, result)}, result)
      for day, applies, result in (("20271231", False, OK), ("20280101", True, NP))),
    Case("not said", edit(), checks={"cash_accounting": (False, OK)}, verdict=OK),
])
def test_taxation_on_receipts(case):
    run(case)
