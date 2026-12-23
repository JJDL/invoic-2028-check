"""Values that stand in the wrong place, contain a line break or have an unclear decimal mark."""
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_mapping import LINE, SELLER, TOTALS, build, status
from test_tree import message

from invoic_check.edifact.directory import load_directory
from invoic_check.edifact.lexer import Problem
from invoic_check.edifact.tree import Segment, parse
from invoic_check.mapping.engine import map_message
from invoic_check.mapping.values import number
from invoic_check.model import Status


def misplace(msg, index):
    """The message with segment `index` marked as misplaced."""
    def visit(group):
        problem = Problem("out_of_order", "DTM is out of order", index, 0)
        group.segments = [Segment(s._raw, load_directory(msg.directory), s.group, problem) if s.index == index
                          else s for s in group.segments]
        for sub in group.groups:
            visit(sub)
    visit(msg.root)
    return msg


HEAD = "BGM+380+R1'DTM+137:20240105:102'DTM+35:20240103:102'"  # segments 3, 4, 5


def test_a_value_from_a_misplaced_segment_is_ambiguous():
    inv = map_message(misplace(message(HEAD + SELLER + "UNS+S'"), 5))
    found = inv.at("BG-13/BT-72")
    assert found.status == Status.AMBIGUOUS and found.target is None and found.sources[0].raw == "20240103"
    assert "segment 5" in found.note and "out of order" in found.note
    assert inv.value("BT-2") == "2024-01-05"


def test_every_value_of_a_misplaced_segment_is_ambiguous():
    inv = map_message(misplace(message(HEAD + SELLER + "UNS+S'"), 6))
    for path in ("BG-4/BT-27", "BG-4/BT-29[1]", "BG-4/BG-5/BT-35", "BG-4/BG-5/BT-40"):
        assert status(inv, path) == Status.AMBIGUOUS and "segment 6" in inv.at(path).note
    assert inv.value("BG-4/BT-31") == "DE1"


@pytest.mark.parametrize("second", ["20240105", "20240109"])
@pytest.mark.parametrize("wrong", [4, 5])
def test_a_misplaced_segment_beside_a_proper_one(second, wrong):
    msg = message(f"BGM+380+R1'DTM+137:20240105:102'DTM+137:{second}:102'UNS+S'")
    found = map_message(misplace(msg, wrong)).at("BT-2")
    proper = 9 - wrong
    assert found.status == Status.AMBIGUOUS and found.target is None and len(found.sources) == 2
    assert f"segment {wrong}" in found.note and f"segment {proper} (DTM) says" in found.note


def test_a_line_break_makes_a_value_ambiguous():
    for broken in ("\n", "\r\n"):
        inv = build(parties=SELLER.replace("Weg 1", f"Weg{broken} 1").replace("DE1", f"DE{broken}1"),
                    totals=TOTALS.replace("MOA+9:23.80", f"MOA+9:23{broken}.80"))
        for path in ("BG-4/BG-5/BT-35", "BG-4/BT-31", "BG-22/BT-115"):
            assert status(inv, path) == Status.AMBIGUOUS and "line break" in inv.at(path).note, path
    assert status(build(header="FTX+DOC+++urn?:a\nb'"), "BG-2/BT-24") == Status.AMBIGUOUS
    assert status(build(parties=SELLER.replace("GmbH", "Gm\nbH")), "BG-4/BT-27") == Status.AMBIGUOUS


def test_a_line_break_in_free_text_is_kept():
    inv = build(header="FTX+AAB+++30 Tage\nnetto'FTX+AAI+++a\nb'",
                middle="CUX+2:EUR'ALC+A+Treue\nrabatt'MOA+204:1'",
                lines=LINE.replace("Schraube", "Schraube\nM4"))
    assert inv.value("BT-20") == "30 Tage\nnetto" and inv.value("BG-1[1]/BT-22") == "a\nb"
    assert inv.value("BG-25[1]/BG-31/BT-153") == "Schraube\nM4"
    assert inv.value("BG-20[1]/BT-97") == "Treue\nrabatt"


NOT_NUMBERS = ["1,50", "1,234", "1.2.3", "1E5", "NaN", "Infinity", "٣",
               "1 000", "1.234,5", "abc", "-", "5."]


@pytest.mark.parametrize("raw", NOT_NUMBERS)
def test_an_amount_that_is_no_plain_number_is_ambiguous(raw):
    if raw == "٣":
        text = "UNB+UNOW:4+S+R+240101:1200+I'UNH+M+INVOIC:D:01B:UN'BGM+380+R1'UNS+S'MOA+9:٣'UNT+5+M'UNZ+1+I'"
        inv = map_message(parse(text.encode())[0])
    else:
        inv = build(totals=TOTALS.replace("MOA+9:23.80", f"MOA+9:{raw}"))
    found = inv.at("BG-22/BT-115")
    assert found.status == Status.AMBIGUOUS and found.target is None and found.note
    assert found.sources[0].tag == "MOA" and found.sources[0].raw == raw


def test_the_note_explains_a_comma_without_una():
    note = build(totals=TOTALS.replace("MOA+9:23.80", "MOA+9:1,50")).at("BG-22/BT-115").note
    assert "'1,50'" in note and "decimal mark" in note and "UNA" in note


@pytest.mark.parametrize("old, new, path", [
    ("QTY+47:2:PCE", "QTY+47::PCE", "BG-25[1]/BT-129"), ("PRI+AAA:10", "PRI+AAA", "BG-25[1]/BG-29/BT-146"),
    ("MOA+203:20.00", "MOA+203", "BG-25[1]/BT-131")])
def test_a_qualifier_without_its_number_gives_no_value(old, new, path):
    inv = build(lines=LINE.replace(old, new))
    assert status(inv, path) in (None, Status.MISSING)  # ruling 44
    assert any(new[:3] in w and "does not give it" in w for w in inv.warnings)


def test_a_required_quantity_left_empty_is_missing():
    assert status(build(lines=LINE.replace("QTY+47:2", "QTY+47:")), "BG-25[1]/BT-129") == Status.MISSING


def test_a_rate_that_is_not_given_is_not_ambiguous():
    inv = build(lines=LINE.replace(":::19+S", "+E"))
    assert inv.at("BG-25[1]/BG-30/BT-152") is None


@given(st.decimals(allow_nan=False, allow_infinity=False, places=2, min_value=-10**6, max_value=10**6))
def test_only_the_mark_in_force_separates_decimals(value):
    point = format(value, "f")
    comma = point.replace(".", ",")
    assert number(point, ".")[0] == point and Decimal(number(comma, ",")[0]) == value
    assert number(comma, ".")[0] is None and number(point, ",")[0] is None
