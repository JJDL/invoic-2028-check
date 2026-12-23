"""Rulings 47 to 58: attachments, discount terms, line dates, control characters, codes without a place."""
import base64

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_mapping import LINE, SELLER, TOTALS, build, status

from invoic_check.edifact.tree import parse
from invoic_check.mapping.engine import map_message
from invoic_check.model import Status


def with_objects(*objects: tuple[bytes, str], efi="EFI+a.bin:Anlage'RFF+ATS:D1'"):
    body = f"UNB+UNOC:4+S+R+240101:1200+I'UNH+M+INVOIC:D:14B:UN'BGM+380+1'{efi}UNS+S'UNT+6+M'".encode()
    for i, (data, mime) in enumerate(objects, 1):
        body += b"UNO+P%d+1:D1+13:%s+%d'%sUNP+%d+P%d'" % (i, mime.encode(), len(data), data, len(data), i)
    return map_message(parse(body + b"UNZ+1+I'")[0])


@given(st.binary(min_size=1, max_size=80), st.sampled_from(["", "text/plain", "application/pdf"]))
def test_every_attachment_decodes_to_its_own_bytes(data, mime):
    found = with_objects((data, mime)).at("BG-24[1]/BT-125")
    assert base64.b64decode(found.target, validate=True) == data
    assert found.status == Status.DIFFERENT_FORM


def test_an_attachment_that_looks_like_base64_is_named():
    looks = base64.b64encode(b"%PDF-1.7 some content")
    assert "decode" in with_objects((looks, "")).at("BG-24[1]/BT-125").note
    assert "decode" not in with_objects((b"%PDF-1.7 \xff", "")).at("BG-24[1]/BT-125").note


def test_objects_for_one_document():
    inv = with_objects((b"one", "text/plain"), (b"two", "text/plain"))
    found, = inv.all("BT-125")
    assert found.status == Status.CONFLICTING and found.target is None and len(found.sources) == 2
    found, = with_objects((b"one", ""), (b"one", "")).all("BT-125")
    assert base64.b64decode(found.target) == b"one" and len(found.sources) == 2


def test_a_file_name_with_a_control_character_is_not_taken():
    inv = with_objects((b"one", ""), efi="EFI+a\x07.bin:Anlage'RFF+ATS:D1'")
    assert "filename" not in inv.at("BG-24[1]/BT-125").attrs and any("a\\x07.bin" in w for w in inv.warnings)


def test_codes_without_a_confirmed_place():
    inv = build(header="FTX+AAT+++Ueberweisung'", parties=SELLER + "RFF+AII:X1'")
    assert inv.at("BG-16/BT-82") is None and inv.at("BG-16/BG-19/BT-90") is None
    assert (inv.value("BG-1[1]/BT-21"), inv.value("BG-1[1]/BT-22")) == ("AAT", "Ueberweisung")
    assert any("RFF+AII" in w and "'X1'" in w for w in inv.warnings)


def test_a_scheme_taken_from_a_code_is_explained():
    inv = build()
    party, item = inv.at("BG-4/BT-29[1]"), inv.at("BG-25[1]/BG-31/BT-157")
    assert party.status == item.status == Status.ONE_TO_ONE
    assert "0088" in party.note and "3055 = 9" in party.note
    assert "0160" in item.note and "7143 = EN" in item.note
    stated = build(parties="NAD+SE+4000001000005:0088++X'").at("BG-4/BT-29[1]")
    assert stated.attrs == {"scheme": "0088"} and stated.note == ""


@pytest.mark.parametrize("kind", ["999", "3800", "XYZ"])
def test_an_unknown_document_type_is_ambiguous(kind):
    found = build(kind=kind).at("BT-3")
    assert found.status == Status.AMBIGUOUS and found.target is None and kind in found.note


EUR = "CUX+2:EUR:4'"


@pytest.mark.parametrize("terms, words", [
    ("PAT+22++5:3:D:10'PCD+12:2'", ["Discount", "10 Day", "Date of invoice", "2 %"]),
    ("PAT+22'DTM+12:20240110:102'PCD+12:3'", ["2024-01-10", "3 %"]),
    ("PAT+22'MOA+52:1.50'", ["1.50", "Discount amount"]),
    ("PAT+20'PCD+15:5'", ["Penalty", "5 %"]),
    ("PAT+3'DTM+12:20240110:102'PCD+12:2'", ["2024-01-10", "2 %"]),
    ("PAT+22'", ["Discount"]),
])
def test_coded_discount_terms_are_ambiguous(terms, words):
    inv = build(middle=EUR + terms)
    found = inv.at("BT-20")
    assert found.status == Status.AMBIGUOUS and found.target is None
    assert all(w in found.note for w in words), found.note
    tags = {s.tag for s in found.sources}
    assert tags == {part.split("+")[0] for part in terms.split("'") if part and part != "PAT+3"}
    assert not [w for w in inv.warnings if "SG8" in w]


def test_coded_discount_terms_beside_a_text_and_a_due_date():
    inv = build(header="FTX+AAB+++2% Skonto'", middle=EUR + "PAT+22'PCD+12:2'PAT+3'DTM+13:20240205:102'")
    found = inv.at("BT-20")
    assert found.status == Status.AMBIGUOUS and "2% Skonto" in found.note
    assert {s.tag for s in found.sources} == {"PAT", "PCD", "FTX"}
    assert inv.value("BT-9") == "2024-02-05"


def test_discount_terms_of_a_line():
    inv = build(lines=LINE.replace("PRI+", "PAT+22'PCD+12:2'PRI+"))
    assert status(inv, "BT-20") == Status.AMBIGUOUS and "SG28[1]" in inv.at("BT-20").sources[0].group


def test_terms_without_a_discount_stay_as_they_were():
    inv = build(header="FTX+AAB+++30 Tage'", middle=EUR + "PAT+3'DTM+13:20240205:102'")
    assert inv.value("BT-20") == "30 Tage" and inv.value("BT-9") == "2024-02-05"
    assert build(middle=EUR + "PAT+1'DTM+13:20240205:102'").at("BT-20") is None


@pytest.mark.parametrize("bad", ["\x00", "\x07", "\x0b", "\x0c", "\x1f", "\x7f", "\x85"])
def test_a_control_character_makes_a_value_ambiguous(bad):
    inv = build(header=f"FTX+AAI+++a{bad}b'", parties=SELLER.replace("Weg", f"W{bad}eg"))
    for path in ("BG-1[1]/BT-22", "BG-4/BG-5/BT-35"):
        assert status(inv, path) == Status.AMBIGUOUS and "control character" in inv.at(path).note
    assert build(header="FTX+AAI+++a\tb'").value("BG-1[1]/BT-22") == "a\tb"


DATE = "BG-25[1]/BG-26/BT-134", "BG-25[1]/BG-26/BT-135"


def line(*dates):
    return LINE.replace("MOA+203", "".join(f"DTM+{code}:{day}:102'" for code, day in dates) + "MOA+203")


def test_a_delivery_date_in_a_line_is_a_period_of_one_day():
    inv = build(lines=line(("35", "20240103")), dates=False)
    for path in DATE:
        assert inv.value(path) == "2024-01-03" and status(inv, path) == Status.DIFFERENT_FORM
        assert "one day" in inv.at(path).note
    assert inv.at("BG-13/BT-72") is None


def test_a_delivery_date_on_some_lines_only_leaves_the_date_missing():
    inv = build(lines=line(("35", "20240103")) + LINE.replace("LIN+1", "LIN+2"), dates=False)
    assert status(inv, "BG-13/BT-72") == Status.MISSING


def test_an_explicit_line_period_wins():
    period = ("167", "20240101"), ("168", "20240131")
    inv = build(lines=line(*period, ("35", "20240110")))
    assert [inv.value(p) for p in DATE] == ["2024-01-01", "2024-01-31"]
    assert any("20240110" in w for w in inv.warnings)
    inv = build(lines=line(*period, ("35", "20240210")))
    for path in DATE:
        assert status(inv, path) == Status.CONFLICTING and "20240210" in inv.at(path).note


def test_half_a_line_period_with_a_delivery_date():
    inv = build(lines=line(("167", "20240101"), ("35", "20240110")), dates=False)
    assert inv.value(DATE[0]) == "2024-01-01" and status(inv, DATE[1]) == Status.AMBIGUOUS
    assert inv.at("BG-13/BT-72") is None


def test_an_unclear_line_date_is_not_a_missing_one():
    inv = build(lines=line(("35", "20240230")), dates=False)
    assert [status(inv, p) for p in DATE] == [Status.AMBIGUOUS] * 2 and inv.at("BG-13/BT-72") is None


def test_an_allowance_code_from_the_list_for_charges():
    inv = build(middle=EUR + "ALC+A++++DI'MOA+204:1.00'")
    assert inv.at("BG-20[1]/BT-98") is None and inv.value("BG-20[1]/BT-92") == "1.00"
    warning, = (w for w in inv.warnings if "'DI'" in w)
    assert "segment" in warning and "5189" in warning and "Discount" in warning
    assert build(middle=EUR + "ALC+C++++FC'MOA+23:1.00'").value("BG-21[1]/BT-105") == "FC"


def test_totals_are_not_touched():
    assert build(totals=TOTALS).value("BG-22/BT-112") == "23.80"
