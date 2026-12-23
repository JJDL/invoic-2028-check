"""Raw EDIFACT text to EN 16931 values. Each function returns (target, note); target None means ambiguous."""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime

Converted = tuple[str | None, str]
Convert = Callable[[str], Converted]

_PLAIN = re.compile(r"-?([0-9]*)(?:([.,])([0-9]+))?")
# UNTDID 2379: name, pattern, digits, what the target leaves out
_TIME, _CENTURY = "time of day left out", "century taken as 20"
_DATES = {"102": ("CCYYMMDD", "%Y%m%d", 8, ""), "203": ("CCYYMMDDHHMM", "%Y%m%d%H%M", 12, _TIME),
          "204": ("CCYYMMDDHHMMSS", "%Y%m%d%H%M%S", 14, _TIME),
          "101": ("YYMMDD", "%Y%m%d", 6, _CENTURY), "2": ("DDMMYY", "%d%m%Y", 6, _CENTURY)}


def text(raw: str) -> Converted:
    return raw, ""


def number(raw: str, mark: str = ".") -> Converted:
    """A plain decimal with the digits as sent. `mark` is the decimal mark that UNA declares.

    EDIFACT allows no thousands separators, but senders use them. A separator other than the declared mark
    that groups exactly three digits ("1,234") can be read both ways.
    """
    match = _PLAIN.fullmatch(raw)
    if not match or not (match[1] or match[3]):
        return None, f"{raw!r} is not a plain number"
    whole, separator, decimals = match.groups()
    if separator and separator != mark and len(decimals) == 3 and 1 <= len(whole) <= 3 and whole != "0":
        return None, f"{raw!r}: {separator!r} is either a decimal mark or a thousands separator"
    target = raw.replace(",", ".")
    notes = ["decimal comma written as a point"] if separator == "," else []
    if not whole:
        target = target.replace(".", "0.")
        notes.append("leading zero added")
    return target, "; ".join(notes)


def date(raw: str, form: str | None) -> Converted:
    """An ISO date from the value in 2380 and its format in 2379."""
    if form not in _DATES:
        return None, f"{raw!r} has " + (f"the date format {form!r}, which is not supported" if form
                                        else "no date format, so day, month and year are not certain")
    name, pattern, size, lost = _DATES[form]
    digits = raw
    if size == 6:
        digits = "20" + raw if form == "101" else raw[:4] + "20" + raw[4:]
    try:
        if not re.fullmatch(f"[0-9]{{{size}}}", raw):
            raise ValueError
        day = datetime.strptime(digits, pattern).date()
    except ValueError:
        return None, f"{raw!r} is not an existing date in the format {name}"
    return day.isoformat(), f"date written as YYYY-MM-DD instead of {name}" + (f"; {lost}" if lost else "")


def period(raw: str, form: str | None) -> tuple[Converted, Converted]:
    """Start and end of a period in format 718 (CCYYMMDD-CCYYMMDD)."""
    parts = raw.split("-") if "-" in raw else [raw[:8], raw[8:]]
    if form != "718" or len(parts) != 2:
        bad = None, f"{raw!r} with the format {form!r} is not a supported period"
        return bad, bad
    return date(parts[0], "102"), date(parts[1], "102")
