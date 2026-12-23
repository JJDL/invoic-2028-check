"""Raw EDIFACT text to EN 16931 values. Each function returns (target, note); target None means ambiguous."""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime

from .roles import COUNTRIES

Converted = tuple[str | None, str]
Convert = Callable[[str], Converted]

_PLAIN = re.compile(r"-?([0-9]*)(?:([.,])([0-9]+))?")
# UNTDID 2379, every format that names one day (ruling 75). 103 (year, week, day) is not among them, since no
# source defines how its weeks are counted.
_DATES = {"2": "DDMMYY", "3": "MMDDYY", "4": "DDMMCCYY", "5": "DDMMCCYYHHMM", "101": "YYMMDD",
          "102": "CCYYMMDD", "105": "YYDDD", "201": "YYMMDDHHMM", "202": "YYMMDDHHMMSS",
          "203": "CCYYMMDDHHMM", "204": "CCYYMMDDHHMMSS", "205": "CCYYMMDDHHMMZHHMM",
          "301": "YYMMDDHHMMZZZ", "302": "YYMMDDHHMMSSZZZ", "303": "CCYYMMDDHHMMZZZ",
          "304": "CCYYMMDDHHMMSSZZZ"}
_ZONES = {"ZHHMM": "[+-][0-9]{4}", "ZZZ": "[A-Za-z]{3}"}
_PARTS = (("CCYY", "%Y"), ("YY", "%Y"), ("DDD", "%j"), ("DD", "%d"), ("HHMM", "%H%M"), ("SS", "%S"),
          ("MM", "%m"))


def text(raw: str) -> Converted:
    return raw, ""


def number(raw: str, mark: str = ".") -> Converted:
    """A plain decimal with the digits as sent. `mark` is the decimal mark in force: from UNA, or the default.

    The other mark is never converted: "1,50" may be a decimal comma that UNA does not declare, or a slip.
    """
    match = _PLAIN.fullmatch(raw)
    if not match or not (match[1] or match[3]):
        return None, f"{raw!r} is not a plain number"
    whole, separator, _ = match.groups()
    if separator and separator != mark:
        return None, (f"{raw!r} contains {separator!r}, but the decimal mark in force is {mark!r} (the one "
                      "UNA declares; '.' without a UNA), so the number is not certain")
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
    name = _DATES[form]
    zone = next((z for z in _ZONES if name.endswith(z)), "")
    pattern = name.removesuffix(zone)
    size, year = len(pattern), pattern.index("YY")
    digits, short = raw[:size], "CC" not in pattern
    if short:
        digits = digits[:year] + "20" + digits[year:]  # ruling 34
    for part, directive in _PARTS:
        pattern = pattern.replace(part, directive)
    try:
        if not re.fullmatch(f"[0-9]{{{size}}}{_ZONES.get(zone, '')}", raw):
            raise ValueError
        day = datetime.strptime(digits, pattern)
        if day.strftime(pattern) != digits:  # strptime takes day 366 of a common year for the next 1 January
            raise ValueError
    except ValueError:
        return None, f"{raw!r} is not an existing date in the format {name}"
    lost = ("; time of day" + (" and time zone" if zone else "") + " left out") if "HH" in name else ""
    return day.date().isoformat(), (f"date written as YYYY-MM-DD instead of {name}{lost}"
                             + ("; century taken as 20" if short else ""))


def country(raw: str) -> Converted:
    return (raw, "") if raw in COUNTRIES else (None, f"{raw!r} is not a country code of ISO 3166-1")


def period(raw: str, form: str | None) -> tuple[Converted, Converted]:
    """Start and end of a period in format 718 (CCYYMMDD-CCYYMMDD)."""
    parts = raw.split("-") if "-" in raw else [raw[:8], raw[8:]]
    if form != "718" or len(parts) != 2:
        bad = None, f"{raw!r} with the format {form!r} is not a supported period"
        return bad, bad
    return date(parts[0], "102"), date(parts[1], "102")
