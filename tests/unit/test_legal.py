import re

import pytest
from tests.unit.invoices import BASE, ONE_RATE, invoice

from invoic_check.legal import ROWS, exempt_but_taxed, legal_checks
from invoic_check.model import Finding, Status, Verdict
from invoic_check.verdict import decide

OK, NE, NP = Verdict.EXTRACTABLE, Verdict.NOT_EXTRACTABLE, Verdict.NEEDS_PERSON
FREE, AMB, CON = Status.FREE_TEXT_ONLY, Status.AMBIGUOUS, Status.CONFLICTING
NOTE = "BG-1[1]/BT-22"
NOT_DECISIVE = {"BT-3", "BT-5", "BT-110", "BT-106", "BT-109", "BT-112", "BT-118", "BT-40", "BT-55", "BT-126",
                "BT-130",
                "BT-131", "BT-151", "BT-152"}


def run(inv):
    checks = legal_checks(inv)
    assert [c.key for c in checks] == [r.key for r in ROWS] and len(checks) == 19
    assert all(c.reason for c in checks)
    assert all(c.applies or (c.result is OK and not c.findings) for c in checks)
    return {c.key: c for c in checks}, decide(checks)


@pytest.mark.parametrize("base", [BASE, ONE_RATE])
def test_a_complete_invoice_passes(base):
    checks, verdict = run(invoice(base=base))
    assert verdict is OK, [c for c in checks.values() if c.result is not OK]
    assert {k for k, c in checks.items() if c.applies} == {
        "seller_name_address", "buyer_name_address", "seller_tax_id", "issue_date", "invoice_number",
        "quantity_description", "supply_date", "net_per_rate", "rate_and_tax"}


@pytest.mark.parametrize("path", [p for p in BASE if p.rsplit("/", 1)[-1] not in NOT_DECISIVE])
def test_each_mandatory_detail_missing_conflicting_or_unclear(path):
    assert run(invoice({path: None}))[1] is NE
    assert run(invoice({path: CON}))[1] is NE
    assert run(invoice({path: AMB}))[1] is NP
    assert run(invoice({path: "  "}))[1] is NE


def zero(category, **notes):
    names = {"text": "BG-23[1]/BT-120", "code": "BG-23[1]/BT-121", "note": NOTE, "buyer": "BG-7/BT-48"}
    return {
        "BG-22/BT-110": "0.00",
        "BG-22/BT-112": "200.00",
        "BG-23[1]/BT-116": "200.00",
        "BG-23[1]/BT-117": "0.00",
        "BG-23[1]/BT-119": "0",
        "BG-25[1]/BG-30/BT-152": "0",
        "BG-23[1]/BT-118": category,
        "BG-25[1]/BG-30/BT-151": category,
        **{names[k]: v for k, v in notes.items()},
    }


TRIANGLE = ("Innergemeinschaftliches Dreiecksgeschäft, "
            "Steuerschuldnerschaft des letzten Abnehmers (§ 25b UStG)")
SECOND_HAND = "Gebrauchtgegenstände/Sonderregelung, § 25a UStG"
RC = "Steuerschuldnerschaft des Leistungsempfaengers"
NO_BUYER = {"BG-7/BT-44": None, "BG-7/BG-8/BT-50": None, "BG-7/BG-8/BT-52": None, "BG-7/BG-8/BT-53": None}
CASH = {NOTE: "Versteuerung nach vereinnahmten Entgelten"}
CASES = [
    ("country only", {"BG-4/BG-5/BT-40": None}, "seller_name_address", NP),
    ("country conflict", {"BG-4/BG-5/BT-40": CON}, "seller_name_address", NE),
    (
        "second address line instead",
        {"BG-4/BG-5/BT-35": None, "BG-4/BG-5/BT-36": "Weg 1"},
        "seller_name_address",
        OK,
    ),
    ("unclear second line", {"BG-4/BG-5/BT-36": AMB}, "seller_name_address", NP),
    (
        "GLN and name",
        {**NO_BUYER, "BG-7/BT-46": "4012345000009", "BG-7/BT-44": "B AG"},
        "buyer_name_address",
        NE,
    ),
    ("only GLN", {**NO_BUYER, "BG-7/BT-46": "4012345000009"}, "buyer_name_address", NP),
    ("nothing at all", NO_BUYER, "buyer_name_address", NE),
    ("tax number", {"BG-4/BT-31": None, "BG-4/BT-32": "12/345"}, "seller_tax_id", OK),
    ("register only", {"BG-4/BT-31": None, "BG-4/BT-30": "HRB 1"}, "seller_tax_id", NE),
    ("kind of number unclear", {"BG-4/BT-31": None, "BG-4/BT-32": AMB}, "seller_tax_id", NP),
    ("unclear alternative", {"BG-4/BT-32": AMB}, "seller_tax_id", OK),
    ("contradictory alternative", {"BG-4/BT-32": CON}, "seller_tax_id", NE),
    ("date that is none", {"BT-2": "2027-02-30"}, "issue_date", NP),
    ("no unit", {"BG-25[2]/BT-130": None}, "quantity_description", NP),
    (
        "article number only",
        {"BG-25[1]/BG-31/BT-153": None, "BG-25[1]/BG-31/BT-155": "A7"},
        "quantity_description",
        NP,
    ),
    (
        "article number as text",
        {"BG-25[1]/BG-31/BT-153": "A7", "BG-25[1]/BG-31/BT-155": "A7"},
        "quantity_description",
        NP,
    ),
    (
        "period",
        {"BG-13/BT-72": None, "BG-13/BG-14/BT-73": "2027-02-01", "BG-13/BG-14/BT-74": "2027-02-28"},
        "supply_date",
        OK,
    ),
    ("half a period", {"BG-13/BT-72": None, "BG-13/BG-14/BT-73": "2027-02-01"}, "supply_date", NE),
    (
        "period per line",
        {
            "BG-13/BT-72": None,
            **{f"BG-25[{n}]/BG-26/BT-{t}": "2027-02-01" for n in (1, 2) for t in (134, 135)},
        },
        "supply_date",
        OK,
    ),
    (
        "period on one line",
        {"BG-13/BT-72": None, "BG-25[1]/BG-26/BT-134": "2027-02-01", "BG-25[1]/BG-26/BT-135": "2027-02-01"},
        "supply_date",
        NE,
    ),
    ("prepayment", {"BT-3": "386", "BG-13/BT-72": None}, "supply_date", None),
    ("prepayment received", {"BT-3": "386", "BT-7": "2027-02-01"}, "receipt_date", OK),
    ("prepayment, date unknown", {"BT-3": "386"}, "receipt_date", None),
    ("cash accounting 2028", {**CASH, "BT-2": "2028-01-01"}, "cash_accounting", OK),
    ("cash accounting 2027", {**CASH, "BT-2": "2027-12-31"}, "cash_accounting", None),
    # amounts, ruling 25: a rate against its lines decides, a total only asks
    ("net total differs by 0.02", {"BG-22/BT-109": "300.02"}, "net_per_rate", OK),
    ("net total differs", {"BG-22/BT-109": "300.03", "BG-22/BT-112": None}, "net_per_rate", NP),
    ("sum of lines differs", {"BG-22/BT-106": "299.00"}, "net_per_rate", NP),
    ("gross total differs", {"BG-22/BT-112": "300.00"}, "net_per_rate", NP),
    ("rate against its line", {"BG-25[1]/BT-131": "199.00"}, "net_per_rate", NE),
    (
        "line sum moved between rates",
        {"BG-25[1]/BT-131": "190.00", "BG-25[2]/BT-131": "110.00"},
        "net_per_rate",
        NE,
    ),
    ("line without amount", {"BG-25[1]/BT-131": None}, "net_per_rate", OK),
    ("allowance total without allowance", {"BG-22/BT-107": "5.00"}, "net_per_rate", NP),
    (
        "allowance only as total",
        {
            "BG-22/BT-107": "5.00",
            "BG-23[1]/BT-116": "195.00",
            "BG-22/BT-109": "295.00",
            "BG-22/BT-112": "340.00",
        },
        "net_per_rate",
        OK,
    ),
    ("no net total", {"BG-22/BT-109": None}, "net_per_rate", OK),
    ("rate in place of category", {"BG-23[1]/BT-118": None}, "net_per_rate", OK),
    ("net not a number", {"BG-23[1]/BT-116": "zweihundert"}, "net_per_rate", NP),
    ("tax 0.02 off", {"BG-23[1]/BT-117": "38.02", "BG-22/BT-110": "45.02"}, "rate_and_tax", OK),
    ("tax 0.03 off", {"BG-23[1]/BT-117": "38.03", "BG-22/BT-110": "45.03"}, "rate_and_tax", NP),
    ("tax 0.99 off", {"BG-23[1]/BT-117": "38.99", "BG-22/BT-110": "45.99"}, "rate_and_tax", NP),
    ("tax 1.00 off", {"BG-23[1]/BT-117": "39.00", "BG-22/BT-110": "46.00"}, "rate_and_tax", NE),
    ("tax total differs", {"BG-22/BT-110": "45.03"}, "rate_and_tax", NE),     # ruling 56
    (
        "allowance",
        {
            "BG-20[1]/BT-92": "10.00",
            "BG-20[1]/BT-96": "19",
            "BG-20[1]/BT-98": "95",
            "BG-25[1]/BT-131": "210.00",
        },
        "agreed_reductions",
        OK,
    ),
    ("allowance without amount", {"BG-20[1]/BT-97": "Rabatt"}, "agreed_reductions", NE),
    ("line allowance without reason", {"BG-25[1]/BG-27[1]/BT-136": "1.00"}, "agreed_reductions", OK),
    ("terms unclear", {"BT-20": (AMB, "PAT 22")}, "agreed_reductions", NP),
    ("discount", {"BT-20": "2 % 10 Tage"}, "agreed_reductions", OK),
    ("discount in free text", {NOTE: (FREE, "3% Skonto")}, "agreed_reductions", NP),
    ("plain terms", {"BT-20": "30 Tage netto, ohne Abzug"}, "agreed_reductions", None),
    ("self-billed", {"BT-3": "389"}, "self_billing", OK),
    ("self-billed 261", {"BT-3": "261"}, "self_billing", OK),
    ("word only", {NOTE: "Gutschrift zu Lieferung 5"}, "self_billing", NP),
    ("type unclear", {"BT-3": (AMB, "389")}, "self_billing", NP),
]
ONE_RATE_CASES = [
    ("rate unknown", {"BG-25[1]/BG-30/BT-152": None}, "rate_and_tax", NE),
    ("tax wrong", {"BG-22/BT-110": "19.00"}, "rate_and_tax", NE),
    ("net against lines", {"BG-22/BT-109": "210.00"}, "net_per_rate", NE),
    ("no net total", {"BG-22/BT-109": None}, "net_per_rate", NE),
    ("exempt without note", zero("E"), "exemption_note", NE),
    ("exempt, text", zero("E", text="Vermietung"), "exemption_note", OK),
    ("exempt, code", zero("E", code="VATEX-EU-132"), "exemption_note", OK),
    ("exempt, coded note", zero("E", note="steuerfrei nach § 4 Nr. 8 UStG"), "exemption_note", OK),
    ("exempt, unrelated note", zero("E", note="Vielen Dank"), "exemption_note", NE),
    ("exempt, free text", zero("E", note=(FREE, "umsatzsteuerfrei")), "exemption_note", NP),
    ("exempt is not taxed", zero("E", text="Vermietung"), "rate_and_tax", None),
    ("exempt with tax", {**zero("E", text="x"), "BG-23[1]/BT-117": "19.00", "BG-22/BT-110": "19.00"},
     "rate_and_tax", NE),
    ("exempt, tax only in total", {**zero("E", text="x"), "BG-22/BT-110": "19.00"}, "rate_and_tax", NE),
    ("category E without rate", {**zero("E", text="x"), "BG-23[1]/BT-119": None}, "rate_and_tax", None),
    ("zero rate Z", zero("Z"), "exemption_note", NP),
    ("reverse charge without note", zero("AE"), "reverse_charge", NE),
    ("reverse charge", zero("AE", text=RC), "reverse_charge", OK),
    ("reverse charge, code", zero("AE", code="VATEX-EU-AE"), "reverse_charge", OK),
    ("reverse charge, coded note", zero("AE", note=RC), "reverse_charge", OK),
    ("reverse charge, free text", zero("AE", note=(FREE, RC)), "reverse_charge", NP),
    ("reverse charge, other reason", zero("AE", text="siehe Anlage"), "reverse_charge", NP),
    ("reverse charge is no exemption", zero("AE", text=RC), "exemption_note", None),
    ("reverse charge by text", zero("E", note=RC), "exemption_note", OK),
    ("reverse charge by a loose text", zero("E", note="13b UStG"), "exemption_note", NP),
    ("reverse charge denied", zero("AE", note=f"Keine {RC}"), "reverse_charge", NP),
    ("street 13b", {NOTE: "Lager Halle 13b"}, "reverse_charge", None),
    ("intra-EU", zero("K", code="VATEX-EU-IC", buyer="ATU12345678"), "intra_eu_supply", OK),
    ("intra-EU without buyer ID", zero("K", code="VATEX-EU-IC"), "intra_eu_supply", NE),
    ("intra-EU without note", zero("K", buyer="ATU12345678"), "intra_eu_supply", NE),
    ("margin", zero("E", note=SECOND_HAND), "margin_travel", OK),
    ("margin on a taxed supply", {NOTE: SECOND_HAND}, "margin_travel", NP),     # ruling 96
    ("margin and tax only in the total", {**zero("E", note=SECOND_HAND), "BG-22/BT-110": "19.00"},
     "margin_travel", NP),
    ("margin, unclear", zero("E", note="Differenzbesteuerung entfällt"), "margin_travel", NP),
    ("triangular", zero("E", note=TRIANGLE, buyer="ATU12345678"), "triangular", OK),
    ("triangular on a taxed supply", {NOTE: TRIANGLE, "BG-7/BT-48": "ATU12345678"}, "triangular", NP),
    ("triangular is no margin scheme", {NOTE: "§ 25 b UStG"}, "margin_travel", None),
    ("triangular without buyer ID", zero("E", note=TRIANGLE), "triangular", NE),
]


@pytest.mark.parametrize("base,changes,key,expected", [
    pytest.param(base, *rest, id=name) for base, cases in ((BASE, CASES), (ONE_RATE, ONE_RATE_CASES))
    for name, *rest in cases])
def test_special_rules(base, changes, key, expected):
    check = run(invoice(changes, base))[0][key]
    assert (check.result if check.applies else None) is expected, check


def test_no_line_and_no_breakdown():
    assert run(invoice(drop=["BG-25"]))[0]["quantity_description"].result is NE
    checks, _ = run(invoice(drop=["BG-23"]))
    assert checks["net_per_rate"].result is NE and "several tax rates" in checks["net_per_rate"].reason


def test_a_rate_of_the_lines_that_the_breakdown_lacks():
    checks, _ = run(invoice(drop=["BG-23[2]"]))
    for key in ("net_per_rate", "rate_and_tax"):
        assert checks[key].result is NE and "7 % rate was not found" in checks[key].reason
    free = {"BG-25[2]/BT-131": "0.00",
            "BG-22/BT-106": "200.00", "BG-22/BT-109": "200.00", "BG-22/BT-110": "38.00",
            "BG-22/BT-112": "238.00"}
    assert run(invoice(free, drop=["BG-23[2]"]))[1] is OK


def test_findings_without_content_do_not_open_a_group():
    inv = invoice(base=ONE_RATE)
    inv.findings += [Finding("BT-116", "BG-23[1]/BT-116", Status.MISSING, note="x"),
                     Finding("BT-153", "BG-25[2]/BG-31/BT-153", Status.NOT_APPLICABLE, note="x")]
    assert run(inv)[1] is OK


def test_the_worse_of_two_findings_for_one_path_counts():
    inv = invoice()
    inv.findings.append(Finding("BT-1", "BT-1", Status.CONFLICTING, note="x"))
    assert run(inv)[1] is NE


@pytest.mark.parametrize(
    "net,tax,expected", [("0.50", "0.05", OK), ("-0.50", "-0.05", OK), ("0.49", "0.05", NP)]
)
def test_half_a_cent_rounds_away_from_zero(net, tax, expected):
    """5 % of 0.50 is 0.025, so 0.03, which is 0.02 away from 0.05; 5 % of 0.49 is 0.02."""
    amounts = {"BG-25[1]/BG-30/BT-152": "5", "BG-22/BT-109": net, "BG-22/BT-110": tax}
    assert run(invoice(amounts, ONE_RATE))[0]["rate_and_tax"].result is expected


UNTAXED = {"BG-23[1]/BT-118": "E", "BG-23[1]/BT-119": "0", "BG-23[1]/BT-117": "0.00",
           "BG-23[2]/BT-118": "E", "BG-23[2]/BT-119": "0", "BG-23[2]/BT-117": "0.00",
           "BG-25[1]/BG-30/BT-151": "E", "BG-25[1]/BG-30/BT-152": "0",
           "BG-25[2]/BG-30/BT-151": "E", "BG-25[2]/BG-30/BT-152": "0",
           "BG-22/BT-110": "0.00", "BG-22/BT-112": "300.00"}
EXEMPT = "Steuerfrei nach § 4 Nr. 12 UStG"


@pytest.mark.parametrize("changes,expected", [
    ({"BG-23[2]/BT-118": "O", "BG-25[2]/BG-30/BT-151": "O", NOTE: EXEMPT}, NP),     # one note, two parts
    ({"BG-23[2]/BT-118": "O", "BG-25[2]/BG-30/BT-151": "O",
      "BG-23[1]/BT-120": EXEMPT, "BG-23[2]/BT-120": "Nicht steuerbar"}, NP),   # a doubt
    ({"BG-23[2]/BT-118": "O", "BG-25[2]/BG-30/BT-151": "O",
      "BG-23[1]/BT-121": "VATEX-EU-132", "BG-23[2]/BT-121": "VATEX-EU-O"}, OK),
    ({"BG-23[1]/BT-118": "AE", "BG-25[1]/BG-30/BT-151": "AE", NOTE: RC}, NE),       # ruling 49
    ({"BG-23[1]/BT-118": "AE", "BG-25[1]/BG-30/BT-151": "AE", NOTE: EXEMPT}, OK),
])
def test_a_note_covers_only_its_part_of_the_invoice(changes, expected):
    assert run(invoice({**UNTAXED, **changes}))[0]["exemption_note"].result is expected


@pytest.mark.parametrize("country,buyer,expected", [("AT", None, NP), ("AT", "ATU12345678", None),
                                                    ("CH", None, None), ("DE", None, None)])
def test_exempt_supply_to_another_eu_state(country, buyer, expected):
    inv = invoice({**zero("E", note=EXEMPT, buyer=buyer), "BG-7/BG-8/BT-55": country}, ONE_RATE)
    checks, verdict = run(inv)
    check = checks["intra_eu_supply"]
    assert (check.result if check.applies else None) is expected and (verdict is OK) is (expected is None)


@pytest.mark.parametrize("path,key,text,expected", [
    ("BG-13/BT-72", "supply_date", "Leistungszeitraum: Januar 2027", NP),
    ("BG-13/BT-72", "supply_date", "Das Lieferdatum folgt", NE),
    ("BG-4/BT-31", "seller_tax_id", "Unsere Steuernummer: 12/345/67890", NP),
    ("BG-4/BT-31", "seller_tax_id", "Ihre USt-IdNr.: DE987654321", NE),
])
def test_a_detail_named_only_in_a_text(path, key, text, expected):
    assert run(invoice({path: None, NOTE: text}))[0][key].result is expected


def test_reasons_say_what_was_looked_for():
    for inv in (invoice(), invoice(drop=["BG-25", "BG-23"]), invoice(zero("AE"), ONE_RATE)):
        for check in run(inv)[0].values():
            assert not re.search("^No text about|contains no|no text says|does not exist", check.reason)


@pytest.mark.parametrize("base", [BASE, ONE_RATE])
@pytest.mark.parametrize("value,expected", [(None, NP), (AMB, NP), (CON, NE), ("CHF", OK)])
def test_amounts_need_a_clear_currency(base, value, expected):
    """Ruling 74."""
    checks, verdict = run(invoice({"BT-5": value}, base))
    assert {checks[k].result for k in ("net_per_rate", "rate_and_tax")} == {verdict} == {expected}
    assert "BT-5" in checks["net_per_rate"].findings and "BT-5" in checks["rate_and_tax"].findings


@pytest.mark.parametrize("changes,applies,expected", [
    ({"BT-2": "2028-01-01"}, True, NP), ({"BT-2": "2027-12-31"}, False, OK),
    ({"BT-2": "2028-01-01", **CASH}, True, OK), ({"BT-2": "2028-01-01", NOTE: "Istversteuerung"}, True, NP),
    ({"BT-2": "2028-01-01", "BT-8": (CON, "432")}, True, NP), ({"BT-2": "2028-01-01", "BT-8": "35"}, False,
    OK),
])
def test_tax_due_on_payment_hints_at_cash_accounting(changes, applies, expected):
    """Ruling 78."""
    check = run(invoice({"BT-8": "432", **changes}))[0]["cash_accounting"]
    assert (check.applies, check.result) == (applies, expected)


def test_a_period_that_ends_before_it_starts_fails():
    """Ruling 77: the mapping marks both ends as conflicting."""
    header = {"BG-13/BG-14/BT-73": CON, "BG-13/BG-14/BT-74": CON}
    line = {"BG-25[1]/BG-26/BT-134": CON, "BG-25[1]/BG-26/BT-135": CON}
    for changes in (header, line, {**header, "BG-13/BT-72": None}, {**line, "BG-13/BT-72": None}):
        assert run(invoice(changes))[0]["supply_date"].result is NE


def test_a_missing_end_of_one_line_is_named():
    period = {f"BG-25[{n}]/BG-26/BT-{t}": "2027-02-01" for n in (1, 2) for t in (134, 135)}
    changes = {**period, "BG-13/BT-72": None, "BG-25[2]/BG-26/BT-135": None}
    check = run(invoice(changes))[0]["supply_date"]
    assert check.result is NE and "BG-25[2]/BG-26/BT-135" in check.findings


@pytest.mark.parametrize("changes,expected", [
    ({}, OK), ({"BG-22/BT-109": None}, NE), ({"BG-22/BT-110": None}, NE),
    ({"BG-25[1]/BG-30/BT-152": None}, NE), ({"BG-22/BT-109": CON}, NE),
])
def test_one_rate_that_only_the_lines_state(changes, expected):
    """Ruling 88: line rate, net total and tax total, no breakdown."""
    assert not any(p.startswith("BG-23") for p in ONE_RATE)
    assert run(invoice(changes, ONE_RATE))[1] is expected


@pytest.mark.parametrize("changes,expected", [
    ({"BG-23[1]/BT-118": None}, OK), ({"BG-23[1]/BT-118": AMB}, NP),
    ({"BG-25[1]/BG-30/BT-151": None}, OK), ({"BG-25[1]/BG-30/BT-151": AMB}, NP),
    ({"BG-22/BT-110": None}, OK), ({"BG-22/BT-110": AMB}, NP), ({"BG-22/BT-110": CON}, NE),
    ({"BG-22/BT-110": None, "BG-23[1]/BT-117": None}, NE),
])
def test_category_and_total_tax_beside_a_complete_breakdown(changes, expected):
    """Ruling 89."""
    assert run(invoice(changes))[1] is expected


@pytest.mark.parametrize("path", ["BG-22/BT-106", "BG-22/BT-109", "BG-22/BT-112", "BG-25[1]/BT-131"])
@pytest.mark.parametrize("status", [CON, AMB])
def test_unclear_totals_need_a_person(path, status):
    """Ruling 90."""
    assert run(invoice({path: status}))[1] is NP


def test_an_exemption_text_beside_tax_is_only_a_warning():
    """Ruling 92."""
    inv = invoice({NOTE: EXEMPT})
    assert run(inv)[1] is OK and [s.segment for s in exempt_but_taxed(inv)] == [7]
    assert run(invoice({NOTE: RC}))[1] is NP
    for changes, base in (({NOTE: "Vielen Dank"}, BASE), (zero("E", note=EXEMPT), ONE_RATE)):
        assert not exempt_but_taxed(invoice(changes, base))


@pytest.mark.parametrize("notes,expected", [
    ((EXEMPT, "Vielen Dank"), OK), ((EXEMPT, "Kein Skonto"), OK), ((EXEMPT, "Dies gilt nicht"), NP),
    (("Es ist nicht so, dass", EXEMPT), NP), ((EXEMPT, "f\u00fcr Position 2"), NP),
    ((EXEMPT, "Hinweis ist entfallen"), NP),
])
def test_notes_are_read_together(notes, expected):
    """Ruling 82."""
    texts = {f"BG-1[{n}]/BT-22": text for n, text in enumerate(notes, 1)}
    assert run(invoice({**zero("E"), **texts}, ONE_RATE))[0]["exemption_note"].result is expected


def test_a_party_given_only_by_a_number_needs_its_country_too():
    changes = {**NO_BUYER, "BG-7/BT-46": "4012345000009", "BG-7/BG-8/BT-55": None}
    check = run(invoice(changes))[0]["buyer_name_address"]
    assert check.result is NP and "BG-7/BG-8/BT-55" in check.findings


def test_margin_goods_beside_taxed_goods_need_a_person():
    """Ruling 96."""
    second = {"BG-23[2]/BT-118": "E", "BG-23[2]/BT-119": "0", "BG-23[2]/BT-117": "0.00",
              "BG-25[2]/BG-30/BT-151": "E", "BG-25[2]/BG-30/BT-152": "0", "BG-22/BT-110": "38.00",
              "BG-22/BT-112": "338.00", "BG-23[2]/BT-120": SECOND_HAND}
    checks, verdict = run(invoice(second))
    assert checks["margin_travel"].result is NP and checks["exemption_note"].result is OK and verdict is NP


def test_a_line_without_a_rate_is_not_called_a_second_rate():
    """Ruling 104."""
    both = {k: v for k, v in BASE.items() if not k.startswith("BG-23") and "BG-25[2]/BG-30" not in k}
    check = run(invoice(base=both))[0]["net_per_rate"]
    assert check.result is NE and "several" not in check.reason
    assert "Some lines state no tax rate" in check.reason


def test_gutschrift_as_the_name_of_the_document():
    """Ruling 102."""
    def result(name, **kw):
        return {c.key: c for c in legal_checks(invoice(kw), [name])}["self_billing"]
    assert result("Gutschrift").result is NP and not result("Rechnung").applies
    assert not result("Gutschrift", **{"BT-3": "381"}).applies
