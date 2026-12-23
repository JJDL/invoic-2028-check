"""Minimal, independent cutter for the official EDIFACT samples (UNA:+.?*').

Only for checking evidence: it gives the segments with the numbering of model.Source (1-based, UNA not
counted) and the plain data elements. It knows no directory and imports nothing from src/.
"""

from __future__ import annotations

import hashlib
import re

SERVICE = b"UNA:+.?*'"


def text(data: bytes) -> str:
    """UTF-8, or Windows-1252 where the bytes are not UTF-8 (one byte 0x92 in sample 8)."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252")


def split(value: str, sep: str) -> list[str]:
    """Split at sep unless a release character stands before it; release characters stay in the parts."""
    parts, current, i = [], "", 0
    while i < len(value):
        if value[i] == "?" and i + 1 < len(value):
            current += value[i : i + 2]
            i += 2
        elif value[i] == sep:
            parts.append(current)
            current = ""
            i += 1
        else:
            current += value[i]
            i += 1
    return [*parts, current]


def release(value: str) -> str:
    return re.sub(r"\?(.)", r"\1", value, flags=re.S)


def segments(data: bytes) -> list[list[list[str]]]:
    """[segment][element][component], tag first; index 0 of the list is segment 1 (UNB)."""
    if not data.startswith(SERVICE):
        raise ValueError("only for files with the service string of the official samples")
    body = text(data)[len(SERVICE) :]
    # The object after UNO is not EDIFACT text. Its content is made a segment of its own, tag "(object)".
    body = re.sub(r"(UNO\+[^']*')(.*?)(UNP\+)", r"\1(object)+\2'\3", body, flags=re.S)
    out = []
    for seg in split(body, "'"):
        seg = seg.lstrip("\r\n")
        if seg.strip():
            out.append([[release(c) for c in split(e, ":")] for e in split(seg, "+")])
    return out


def components(segment: list[list[str]]) -> set[str]:
    """All non-empty data element values of a segment, without the tag."""
    return {c for element in segment[1:] for c in element if c}


def object_summary(segments: list[list[list[str]]], uno: int) -> str:
    """Length and SHA-256 of the object that follows the UNO segment with this number."""
    tag, content = segments[uno]  # index of the next segment; the object is plain base64 in the samples
    if tag != ["(object)"] or len(content) != 1:
        raise ValueError(f"no plain object after segment {uno}")
    data = content[0].encode("utf-8")
    return f"{len(data)} bytes, SHA-256 {hashlib.sha256(data).hexdigest()}"


def replace(data: bytes, number: int, old: str, new: str) -> bytes:
    """The file with the second component of a segment's first element changed; only before a UNO object."""
    parts = split(text(data)[len(SERVICE) :], "'")
    index = [i for i, part in enumerate(parts) if part.strip()][number - 1]
    elements = split(parts[index], "+")
    values = split(elements[1], ":")
    if values[1] != old:
        raise ValueError(f"segment {number} has {values[1]!r}, not {old!r}")
    values[1] = new
    elements[1] = ":".join(values)
    parts[index] = "+".join(elements)
    return SERVICE + "'".join(parts).encode("utf-8")
