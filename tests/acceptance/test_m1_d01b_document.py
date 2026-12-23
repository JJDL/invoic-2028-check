"""M1-01: number, date, type, currency and preceding invoice in D.01B (BT-1, BT-2, BT-3, BT-5, BG-3).

Files below vendor/edifact-mapping/src/Mapping/D01B. Catches: a value read from the wrong place or in the
wrong
date format, a guess where the file is unclear, a contradiction that passes.
"""

import pytest
from tests.acceptance.test_verdict_unsafe import ftx
from tests.support.d01b_cases import (
    AAK,
    AMB,
    BGM,
    CONF,
    CUX,
    D137,
    DIFF,
    FREE,
    MISS,
    NA,
    NE,
    NOTE,
    NP,
    OK,
    ONE,
    Case,
    absent,
    after,
    at,
    edit,
    params,
    run,
)

NUMBER, TYPE, DATE, CURRENCY = "C106/1004#1", "C002/1001#1", "C507/2380#1", "C504/6345#1"
REF = "C506/1154#1"


def bgm(new: str) -> bytes:
    return edit((BGM, new + "\n"))


# --- BT-1, segments.xml:163
@params([
    Case("released characters", bgm("BGM+380+RE?+1?:2??+9'"), {"BT-1": at("RE+1:2?", ONE, (3, NUMBER))},
         {"invoice_number": OK}, OK),
    Case("leading zeros", bgm("BGM+380+000417+9'"), {"BT-1": at("000417", ONE, (3, NUMBER))},
         {"invoice_number": OK}, OK),
    # 1056 is the version (segments.xml:164): not part of the number, but not to be lost
    Case("version", bgm("BGM+380+RE-1:V2+9'"), {"BT-1": at("RE-1", ONE, (3, NUMBER))}, verdict=OK,
         warned=(3,)),
    Case("missing", bgm("BGM+380++9'"), {"BT-1": absent(MISS), "BT-3": at("380", ONE, (3, TYPE))},
         {"invoice_number": NE}, NE),
    # ruling 45: one segment too many keeps its meaning
    Case("second number", bgm("BGM+380+RE-1+9'\nBGM+380+RE-2+9'"),
         {"BT-1": at(None, CONF, (3, NUMBER, "RE-1"), (4, NUMBER, "RE-2")),
          "BT-3": at("380", ONE, (3, TYPE), (4, TYPE))}, {"invoice_number": NE}, NE),
    # ruling 80: the identical twin directly behind it casts no doubt on the dates that follow
    Case("same number twice", bgm("BGM+380+RE-1+9'\nBGM+380+RE-1+9'"),
         {"BT-1": at("RE-1", ONE, (3, NUMBER), (4, NUMBER))}, {"invoice_number": OK}, OK),
    # ruling 33
    Case("line break", bgm("BGM+380+RE-1\n7+9'"), {"BT-1": at(None, AMB, (3, NUMBER, "RE-1\n7"))},
         {"invoice_number": NP}, NP),
    # ruling 53: a required detail that only a free text names
    Case("only in a text", edit((BGM, "BGM+380++9'\n"), after(NOTE, ftx("Rechnungsnummer: RE-2028-00417"))),
         {"BT-1": at(None, FREE, (8, "C108/4440#1", "Rechnungsnummer: RE-2028-00417"))},
         {"invoice_number": NP}, NP),
])
def test_invoice_number(case):
    run(case)


# --- BT-2, codes.xml:2011; formats codes.xml:2763-2839. 17 January 2028 is day 017; ruling 34 for the
# century.
# Ruling 75: every format that names one day; a time or time zone is left out with a note.
@pytest.mark.parametrize("raw, code, day", [
    ("170128", "2", "2028-01-17"), ("030428", "2", "2028-04-03"),
    ("011728", "3", "2028-01-17"), ("030428", "3", "2028-03-04"),
    ("03042028", "4", "2028-04-03"), ("030420280915", "5", "2028-04-03"),
    ("280117", "101", "2028-01-17"), ("20280117", "102", "2028-01-17"),
    ("28017", "105", "2028-01-17"), ("28366", "105", "2028-12-31"),  # 2028 is a leap year
    ("2801170915", "201", "2028-01-17"), ("280117091530", "202", "2028-01-17"),
    ("202801170915", "203", "2028-01-17"), ("20280117091530", "204", "2028-01-17"),
    ("202801170915?+0100", "205", "2028-01-17"),
    ("2801170915CET", "301", "2028-01-17"), ("280117091530CET", "302", "2028-01-17"),
    ("202801170915CET", "303", "2028-01-17"), ("20280117091530CET", "304", "2028-01-17"),
])
def test_every_format_that_names_a_day(raw, code, day):
    data = edit((D137, f"DTM+137:{raw}:{code}'\n"))
    run(Case(code, data, {"BT-2": at(day, DIFF, (4, DATE, raw.replace("?", "")))}, {"issue_date": OK}, OK))


@pytest.mark.parametrize("raw, code", [
    ("0117", "106"), ("017", "107"), ("202801", "610"), ("2028", "602"), ("202803", "616"), ("0915", "401"),
    ("2028010120280131", "718"),  # a period
    ("28031", "103"),  # ruling 75: no source defines the week count
    ("20280117", ""),  # no format code: nothing says how to read it
    ("20280230", "102"), ("20281701", "102"), ("280117", "102"), ("Januar", "102"),  # no such day
])
def test_a_value_that_names_no_day_is_ambiguous(raw, code):
    """Ruling 75; MAPPING.md, BT-2: other formats are ambiguous."""
    data = edit((D137, f"DTM+137:{raw}{':' + code if code else ''}'\n"))
    run(Case("x", data, {"BT-2": at(None, AMB, (4, DATE, raw))}, {"issue_date": NP}, NP))


@params([
    Case("missing", edit((D137, "")), {"BT-2": absent(MISS)}, {"issue_date": NE}, NE),
    Case("empty", edit((D137, "DTM+137::102'\n")), {"BT-2": absent(MISS)}, {"issue_date": NE}, NE),
    Case("two dates", edit(after(D137, "DTM+137:20280118:102'\n")),
         {"BT-2": at(None, CONF, (4, DATE, "20280117"), (5, DATE, "20280118"))}, {"issue_date": NE}, NE),
    Case("same day in two formats", edit(after(D137, "DTM+137:280117:101'\n")),
         {"BT-2": at("2028-01-17", DIFF, (4, DATE, "20280117"), (5, DATE, "280117"))}, {"issue_date": OK},
         OK),
    # ruling 77: DTM 3 (codes.xml:1887) with a date is only a possible issue date; it is no BT-8 either
    Case("only DTM 3", edit((D137, "DTM+3:20280117:102'\n")),
         {"BT-2": at(None, AMB, (4, DATE, "20280117")), "BT-8": absent()}, {"issue_date": NP}, NP),
    Case("DTM 3 beside it", edit(after(D137, "DTM+3:20280116:102'\n")),
         {"BT-2": at("2028-01-17", DIFF, (4, DATE, "20280117")), "BT-8": absent()}, {"issue_date": OK}, OK,
         warned=(5,)),
    # invoic.xml:20: this DTM belongs to the despatch advice, not to the invoice
    Case("date under a reference", edit((D137, ""), after(AAK, D137)), {"BT-2": absent(MISS)},
         {"issue_date": NE}, NE, warned=(10,)),
    Case("only in a text", edit((D137, ""), after(NOTE, ftx("Rechnungsdatum: 17.01.2028"))),
         {"BT-2": at(None, FREE, (7, "C108/4440#1", "Rechnungsdatum: 17.01.2028"))}, {"issue_date": NP}, NP),
])
def test_issue_date(case):
    run(case)


# --- BT-3, codes.xml:264, 329, 373, 374, 377, 379, 382
@pytest.mark.parametrize("code, self_billing", [
    ("380", False), ("381", False), ("384", False), ("326", False), ("386", False),
    ("389", True), ("261", True),  # ruling 14: the code alone is enough
])
def test_type_codes(code, self_billing):
    run(Case(code, bgm(f"BGM+{code}+RE-1+9'"), {"BT-3": at(code, ONE, (3, TYPE))},
             {"self_billing": (self_billing, OK), "supply_date": (code != "386", OK)}, OK))


@params([
    # ruling 58: not in list 1001 (codes.xml:3-851), but still to be seen in the report
    Case("letters", bgm("BGM+RG+RE-1+9'"), {"BT-3": at(None, AMB, (3, TYPE, "RG")),
                                           "BT-1": at("RE-1", ONE, (3, NUMBER))}),
    # ruling 74
    Case("missing", bgm("BGM++RE-1+9'"),
         {"BT-3": absent(MISS), "BT-1": at("RE-1", ONE, (3, NUMBER))}),
    # 1000 (segments.xml:160) is a name in plain text, no code
    Case("only a name", bgm("BGM+:::Rechnung+RE-1+9'"), {"BT-3": at(None, {MISS, FREE})}),
    Case("invoice and credit note", bgm("BGM+380+RE-1+9'\nBGM+381+RE-1+9'"),
         {"BT-3": at(None, CONF, (3, TYPE, "380"), (4, TYPE, "381")),
          "BT-1": at("RE-1", ONE, (3, NUMBER), (4, NUMBER))}),
])
def test_unclear_type(case):
    run(case)


# --- BT-5, codes.xml:8436. Ruling 74: without a clear currency the net and tax amounts need a person,
# two different invoice currencies are not extractable.
def amounts(result) -> dict:
    return dict(checks={"net_per_rate": result, "rate_and_tax": result}, verdict=result, ubl=False)


@params([
    Case("other currency", edit((CUX, "CUX+2:CHF:4'\n")), {"BT-5": at("CHF", ONE, (21, CURRENCY))},
         verdict=OK),
    Case("no group", edit((CUX, "")), {"BT-5": absent(MISS)}, **amounts(NP)),  # invoic.xml:54, optional
    Case("no code", edit((CUX, "CUX+2'\n")), {"BT-5": absent(MISS)}, **amounts(NP)),
    # codes.xml:8437, 8440: a target or information currency is not the currency of the amounts
    Case("only a target currency", edit((CUX, "CUX+3:USD:4'\n")), {"BT-5": absent(MISS)}, warned=(21,),
         **amounts(NP)),
    Case("only an information currency", edit((CUX, "CUX+6:USD:4'\n")), {"BT-5": absent(MISS)}, warned=(21,),
         **amounts(NP)),
    Case("with a target currency", edit((CUX, "CUX+2:EUR:4+3:USD:4'\n")),
         {"BT-5": at("EUR", ONE, (21, CURRENCY))},
         verdict=OK, warned=(21,)),
    # MAPPING.md, BT-6: read only with a second tax total
    Case("with an information currency", edit(after(CUX, "CUX+6:USD:4'\n")),
         {"BT-5": at("EUR", ONE, (21, CURRENCY)), "BT-6": absent()}, verdict=OK, warned=(22,)),
    Case("two currencies", edit(after(CUX, "CUX+2:USD:4'\n")),
         {"BT-5": at(None, CONF, (21, CURRENCY, "EUR"), (22, CURRENCY, "USD"))}, **amounts(NE)),
    Case("same currency twice", edit(after(CUX, CUX)),
         {"BT-5": at("EUR", ONE, (21, CURRENCY), (22, CURRENCY))},
         verdict=OK),
    Case("line break", edit((CUX, "CUX+2:E\nR:4'\n")), {"BT-5": at(None, AMB, (21, CURRENCY, "E\nR"))},
         **amounts(NP)),
])
def test_currency(case):
    run(case)


# --- BG-3, codes.xml:1538 (OI), 2258 (384), 2045 (171). No row of LEGAL.md uses it: the verdict stays.
def preceding(*lines: str, code: str = "380") -> bytes:
    return edit(("BGM+380+", f"BGM+{code}+"), after(AAK, *(f"{x}'\n" for x in lines)))


P1, P2 = "BG-3[1]/", "BG-3[2]/"


@params([
    Case("none", edit(), {P1 + "BT-25": absent(), P1 + "BT-26": absent()}, verdict=OK),
    *(Case(f"date {code}", preceding("RFF+OI:RE-1", f"DTM+{code}:20271215:102"),
           {P1 + "BT-25": at("RE-1", ONE, (11, REF)),
            P1 + "BT-26": at("2027-12-15", DIFF, (12, DATE, "20271215"))},
           verdict=OK) for code in ("384", "171")),
    Case("equal dates", preceding("RFF+OI:RE-1", "DTM+384:20271215:102", "DTM+171:271215:101"),
         {P1 + "BT-26": at("2027-12-15", DIFF, (12, DATE, "20271215"), (13, DATE, "271215"))}, verdict=OK),
    Case("different dates", preceding("RFF+OI:RE-1", "DTM+384:20271215:102", "DTM+171:20271216:102"),
         {P1 + "BT-25": at("RE-1", ONE, (11, REF)),
          P1 + "BT-26": at(None, CONF, (12, DATE, "20271215"), (13, DATE, "20271216"))}, verdict=OK),
    Case("a month only", preceding("RFF+OI:RE-1", "DTM+384:202712:610"),
         {P1 + "BT-26": at(None, AMB, (12, DATE, "202712"))}, verdict=OK),
    # PATHS.md, rule 3: the index counts the order in the file; a date must not move to the other reference
    Case("two invoices", preceding("RFF+OI:RE-9", "RFF+OI:RE-1", "DTM+384:20271215:102"),
         {P1 + "BT-25": at("RE-9", ONE, (11, REF)), P2 + "BT-25": at("RE-1", ONE, (12, REF)),
          P2 + "BT-26": at("2027-12-15", DIFF, (13, DATE, "20271215"))}, verdict=OK),
    Case("line break", preceding("RFF+OI:RE\n1"), {P1 + "BT-25": at(None, AMB, (11, REF, "RE\n1"))},
         verdict=OK),
    # MAPPING.md, BT-25: RFF IV only in a credit note or a correction
    *(Case(f"IV in {code}", preceding("RFF+IV:RE-1", code=code), {P1 + "BT-25": at("RE-1", ONE, (11, REF))},
           verdict=OK) for code in ("381", "384")),
    Case("IV in 380", preceding("RFF+IV:RE-1"), {P1 + "BT-25": absent(NA)}, verdict=OK, warned=(11,)),
])
def test_preceding_invoice(case):
    run(case)
