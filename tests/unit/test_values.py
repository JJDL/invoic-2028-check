from datetime import date as day
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoic_check.mapping.values import date, number, period

DECIMALS = st.decimals(allow_nan=False, allow_infinity=False, places=4, min_value=-10**9, max_value=10**9)


@given(DECIMALS)
def test_a_point_number_keeps_its_digits(value):
    raw = format(value, "f")
    assert number(raw) == (raw, "")


@given(DECIMALS)
def test_a_declared_comma_changes_only_the_mark(value):
    target, note = number(format(value, "f").replace(".", ","), ",")
    assert target == format(value, "f") and "comma" in note


@given(st.text())
def test_any_text_is_a_number_or_ambiguous(raw):
    for mark in ".,":
        target, note = number(raw, mark)
        if target is None:
            assert note
        else:
            assert Decimal(target).is_finite() and (target == raw or note)
            assert Decimal(target) == Decimal(raw.replace(",", "."))


@pytest.mark.parametrize("raw, mark, target", [
    ("19.9", ".", "19.9"), ("1.234", ".", "1.234"), ("12,50", ".", None), ("1,234", ",", "1.234"),
    ("0,275", ".", None), ("0,275", ",", "0.275"), ("12.50", ",", None),
    ("-3,96", ",", "-3.96"), (".5", ".", "0.5"), ("-,5", ",", "-0.5"),
    ("1,234", ".", None), ("1.234", ",", None), ("1.234,56", ",", None), ("1 234", ".", None),
    ("", ".", None),
    ("5-", ".", None), ("+5", ".", None), ("1e3", ".", None), ("-", ".", None), ("٣", ".", None),
    ("5.", ".", None),
])
def test_numbers(raw, mark, target):
    assert number(raw, mark)[0] == target


@given(st.dates(min_value=day(2000, 1, 1), max_value=day(2099, 12, 31)))
def test_every_date_reads_the_same_in_every_format(value):
    for form, pattern in {"102": "%Y%m%d", "203": "%Y%m%d2359", "204": "%Y%m%d000001",
                          "101": "%y%m%d", "2": "%d%m%y"}.items():
        assert date(value.strftime(pattern), form)[0] == value.isoformat()


@given(st.text(alphabet="0123456789 -٣", max_size=15),
       st.sampled_from(["102", "203", "204", "101", "2", None, "718"]))
def test_a_date_target_is_always_a_real_date(raw, form):
    target, note = date(raw, form)
    assert note
    assert target is None or day.fromisoformat(target)


@pytest.mark.parametrize("raw, form", [("20240230", "102"), ("20241301", "102"), ("202401012460", "203"),
                                       ("20240101", None), ("202401", "610"), ("2024011", "102")])
def test_impossible_or_unknown_dates_are_ambiguous(raw, form):
    assert date(raw, form)[0] is None


def test_period():
    assert [c[0] for c in period("20240101-20240131", "718")] == ["2024-01-01", "2024-01-31"]
    assert [c[0] for c in period("2024010120240131", "718")] == ["2024-01-01", "2024-01-31"]
    assert period("20240101-20240131", "713")[0][0] is None
