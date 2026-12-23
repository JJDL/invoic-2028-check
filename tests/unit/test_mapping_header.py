"""D.01B header, parties and dates: rulings 60, 62, 65, 74 to 80 and 83, and the M1-27 follow-ups."""
import re
from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_mapping import BUYER, LINE, SELLER, build, status
from test_tree import message

from invoic_check.mapping import values
from invoic_check.mapping.roles import COUNTRIES
from invoic_check.model import Status
from invoic_check.paths import vendor_dir

D137, D35 = "DTM+137:20240105:102'", "DTM+35:20240103:102'"
DAY, START, END = "BG-13/BT-72", "BG-13/BG-14/BT-73", "BG-13/BG-14/BT-74"


def header(*dates, **kw):
    return build("".join(f"DTM+{d}'" for d in dates), dates=False, **kw)


def segments(inv, path):
    return [s.segment for s in inv.at(path).sources]


def warned(inv, *words):
    return [w for w in inv.warnings if all(word in w for word in words)]


# --- ruling 75
FORMS = {"2": "%d%m%y", "3": "%m%d%y", "4": "%d%m%Y", "5": "%d%m%Y0915", "101": "%y%m%d", "102": "%Y%m%d",
         "105": "%y%j", "201": "%y%m%d0915", "202": "%y%m%d091530", "203": "%Y%m%d0915",
         "204": "%Y%m%d091530", "205": "%Y%m%d0915+0100", "301": "%y%m%d0915CET", "302": "%y%m%d091530CET",
         "303": "%Y%m%d0915CET", "304": "%Y%m%d091530CET"}


@given(st.dates(date(2000, 1, 1), date(2099, 12, 31)), st.sampled_from(sorted(FORMS)))
def test_every_day_format_gives_the_day_back(day, form):
    target, note = values.date(day.strftime(FORMS[form]), form)
    assert target == day.isoformat() and note
    assert ("time" in note) == (form in ("5", "201", "202", "203", "204", "205", "301", "302", "303", "304"))


@pytest.mark.parametrize("raw, form", [
    ("202801170915 0100", "205"), ("202801170915+01", "205"), ("2801170915", "301"), ("28000", "105"),
    ("27366", "105"), ("28031", "103"), ("202801172515", "203"), ("20280117+0100", "102"),
    ("２８０１１７", "101"), ("28 117", "101")])
def test_a_value_that_does_not_fit_its_format_is_not_read(raw, form):
    assert values.date(raw, form)[0] is None


# --- rulings 74 and 77
def test_type_and_currency_are_missing_when_absent():
    inv = build(kind="", middle="")
    assert status(inv, "BT-3") == status(inv, "BT-5") == Status.MISSING


def test_dtm_3_is_a_possible_issue_date_only_without_137():
    assert status(header("3:20240105:102", "35:20240103:102"), "BT-2") == Status.AMBIGUOUS
    inv = header("137:20240105:102", "3:20240104:102")
    assert inv.value("BT-2") == "2024-01-05" and warned(inv, "segment 5", "DTM+3")


# --- ruling 80
@pytest.mark.parametrize("twin", [D137, ""])
def test_an_identical_twin_casts_no_doubt_on_what_follows(twin):
    msg = message(f"BGM+380+1'{twin}BGM+380+1'{D137}UNS+S'")
    after = next(s for s in reversed(list(msg.root.walk())) if s.tag == "DTM")
    assert [p.code for p in msg.problems if p.code == "too_many"] == ["too_many"]
    assert (after.problem is None) == (not twin)    # with a date between them they are no direct twins


def test_a_repeated_segment_with_another_content_still_casts_doubt():
    msg = message(f"BGM+380+1'BGM+380+2'{D137}UNS+S'")
    assert next(s for s in msg.root.walk() if s.tag == "DTM").problem


def test_a_twin_does_not_end_an_older_doubt():
    msg = message(f"BGM+380+1'BGM+380+2'BGM+380+2'{D137}UNS+S'")
    assert next(s for s in msg.root.walk() if s.tag == "DTM").problem


# --- ruling 65
def test_the_issuer_of_the_invoice_is_only_a_possible_seller():
    inv = build(parties=SELLER.replace("+SE+", "+II+") + BUYER)
    for path in ("BG-4/BT-27", "BG-4/BT-29[1]", "BG-4/BT-31", "BG-4/BG-5/BT-35", "BG-4/BG-5/BT-40"):
        assert status(inv, path) == Status.AMBIGUOUS, path
    assert "II" in inv.at("BG-4/BT-27").note
    beside = build(parties=SELLER + "NAD+II+++Abrechner AG'" + BUYER)
    assert status(beside, "BG-4/BG-5/BT-40") == Status.ONE_TO_ONE and warned(beside, "NAD+II")


# --- rulings 79 and 83
def test_a_region_given_as_a_code_is_another_form():
    inv = build(parties=SELLER.replace("+Ulm++", "+Ulm+BW+") + BUYER)
    assert inv.value("BG-4/BG-5/BT-39") == "BW"
    assert status(inv, "BG-4/BG-5/BT-39") == Status.DIFFERENT_FORM


def test_the_country_list_is_that_of_the_official_rules():
    text = (vendor_dir() / "en16931/ubl/schematron/codelist/EN16931-UBL-codes.sch").read_text("utf-8")
    rule = text.split('context="cac:Country/cbc:IdentificationCode"')[1]
    assert set(re.search(r"contains\(' ([^']+) '", rule)[1].split()) == COUNTRIES


@pytest.mark.parametrize("code", ["EL", "UK", "de", "D", "DEU", "XX"])
def test_a_country_that_is_not_in_iso_3166_is_not_clear(code):
    inv = build(parties=SELLER.replace("+DE'", f"+{code}'") + BUYER, lines=LINE + f"ALI+{code}'")
    assert status(inv, "BG-4/BG-5/BT-40") == status(inv, "BG-25[1]/BG-31/BT-159") == Status.AMBIGUOUS
    assert status(inv, "BG-7/BG-8/BT-55") == Status.ONE_TO_ONE


# --- rulings 60 and 79: numbers
@pytest.mark.parametrize("code", ["ZZZ", ""])
def test_a_number_without_a_kind_may_be_either_tax_number(code):
    odd = f"RFF+{code}:12/345'"
    inv = build(parties=SELLER.replace("RFF+VA:DE1'", odd) + BUYER)
    assert status(inv, "BG-4/BT-31") == status(inv, "BG-4/BT-32") == Status.AMBIGUOUS
    beside = build(parties=SELLER + odd + BUYER)
    assert beside.value("BG-4/BT-31") == "DE1" and beside.at("BG-4/BT-32") is None
    assert warned(beside, "12/345")


def test_a_government_reference_is_a_register_number_as_in_d14b():
    inv = build(parties=SELLER + "RFF+GN:HRB 1'" + BUYER)
    assert status(inv, "BG-4/BT-30") == Status.DIFFERENT_FORM and warned(inv, "segment 8", "D14B")
    same = build(parties=SELLER + "RFF+GN:HRB 1'RFF+XA:HRB 1'" + BUYER)
    assert status(same, "BG-4/BT-30") == Status.ONE_TO_ONE and not same.warnings
    new = build(parties=SELLER + "RFF+GN:HRB 1'" + BUYER, directory="D:14B")
    assert status(new, "BG-4/BT-30") == Status.ONE_TO_ONE and not warned(new, "GN")


# --- rulings 62 and 77: supply date
@pytest.mark.parametrize("code", ["1", "11", "17", "50"])
def test_other_dates_are_only_possible_supply_dates(code):
    inv = header("137:20240105:102", f"{code}:20240103:102")
    assert status(inv, DAY) == Status.AMBIGUOUS and segments(inv, DAY) == [5]
    assert f"DTM+{code}" in inv.at(DAY).note
    with_period = header("137:20240105:102", f"{code}:20240103:102", "263:2024010120240131:718")
    assert with_period.at(DAY) is None and warned(with_period, "segment 5")


def test_the_date_of_an_order_is_no_supply_date():
    order, note = (build(D137 + f"RFF+{c}:1'DTM+171:20240103:102'", dates=False) for c in ("ON", "DQ"))
    assert status(order, DAY) == Status.MISSING and status(note, DAY) == Status.AMBIGUOUS


@given(st.dates(date(2020, 1, 1), date(2030, 1, 1)), st.integers(-400, 400), st.booleans())
def test_a_period_is_conflicting_exactly_when_it_ends_before_it_starts(start, days, one):
    end = start + timedelta(days)
    pair = [f"263:{start:%Y%m%d}{end:%Y%m%d}:718"] if one else [f"194:{start:%Y%m%d}:102",
                                                                f"206:{end:%y%m%d}:101"]
    dates = "".join(f"DTM+{d}'" for d in pair)
    inv = build(D137 + dates, dates=False, lines=LINE.replace("MOA+203", dates + "MOA+203"))
    for a, b in ((START, END), ("BG-25[1]/BG-26/BT-134", "BG-25[1]/BG-26/BT-135")):
        if days < 0:
            assert status(inv, a) == status(inv, b) == Status.CONFLICTING
            assert len(inv.at(a).sources) == len(pair)
        else:
            assert (inv.value(a), inv.value(b)) == (start.isoformat(), end.isoformat())


@pytest.mark.parametrize("code, there, absent", [("167", "BT-134", "BT-135"), ("168", "BT-135", "BT-134")])
def test_half_a_period_names_the_missing_end(code, there, absent):
    inv = build(lines=LINE.replace("MOA+203", f"DTM+{code}:20240102:102'MOA+203"))
    assert inv.value(f"BG-25[1]/BG-26/{there}") == "2024-01-02"
    assert status(inv, f"BG-25[1]/BG-26/{absent}") == Status.MISSING


@pytest.mark.parametrize("code", ["3", "35", "432"])
def test_a_tax_point_code_is_a_convention_of_d14b(code):
    inv = build(f"DTM+{code}'")
    assert inv.value("BT-8") == code and status(inv, "BT-8") == Status.DIFFERENT_FORM
    assert warned(inv, "segment 6", "D14B")
    assert status(build(f"DTM+{code}'", directory="D:14B"), "BT-8") == Status.ONE_TO_ONE


# --- M1-27
@pytest.mark.parametrize("head, day, differs", [
    (D35, "20240103", False), (D35, "20240104", True),
    ("DTM+263:2024010120240131:718'", "20240131", False), ("DTM+263:2024010120240131:718'", "20240201", True),
    ("", "20240103", False)])
def test_a_line_date_that_does_not_fit_the_header_is_reported(head, day, differs):
    inv = build(D137 + head, dates=False, lines=LINE.replace("MOA+203", f"DTM+35:{day}:102'MOA+203"))
    assert bool(warned(inv, "delivery date", "header")) == differs


@pytest.mark.parametrize("old, new, path, wanted", [
    ("++Muster", "++Mus\tter", "BG-4/BT-27", Status.DIFFERENT_FORM),
    ("RFF+VA:DE1", "RFF+VA:DE\t1", "BG-4/BT-31", Status.AMBIGUOUS),
    ("+89073+", "+89\t073+", "BG-4/BG-5/BT-38", Status.AMBIGUOUS)])
def test_a_tab_makes_an_identifier_unclear_but_not_a_name(old, new, path, wanted):
    assert status(build(parties=SELLER.replace(old, new) + BUYER), path) == wanted


def test_the_warning_for_a_code_says_that_a_newer_directory_has_it():
    inv = build(kind="261", directory="D:96A")
    assert status(inv, "BT-3") == Status.DIFFERENT_FORM and warned(inv, "261", "newer")
    unknown = build(kind="RG")
    assert status(unknown, "BT-3") == Status.AMBIGUOUS and not warned(unknown, "newer")


def test_a_party_given_only_by_a_number_lacks_its_country_too():
    inv = build(parties=SELLER + "NAD+BY+4000002000004::9'")
    assert status(inv, "BG-7/BG-8/BT-55") == Status.MISSING and inv.value("BG-7/BT-46") == "4000002000004"
