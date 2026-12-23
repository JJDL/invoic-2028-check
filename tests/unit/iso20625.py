"""Reads the official ISO 20625 XML twins of the EDIFACT samples, and our tree, into the same flat form."""
from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher

from lxml import etree

from invoic_check.edifact.tree import Group

Flat = list[tuple[str, tuple[tuple[str, str], ...]]]  # ("SG2[1] NAD", (("C080/3036#1", "text"), ...))


def from_xml(data: bytes) -> Flat:
    out: Flat = []

    def values(node, prefix: str = ""):
        for child in node:
            kind, number, nth = re.fullmatch(r"([DC])_(\w+?)(?:_(\d+))?", child.tag).groups()
            if kind == "C":
                yield from values(child, f"{number}[{nth or 1}]/")
            elif child.text:
                yield f"{prefix}{number}#{nth or 1}", child.text

    def visit(node, path: str):
        seen: Counter[str] = Counter()
        for child in node:
            if not isinstance(child.tag, str):
                continue
            name = child.tag[2:]
            if child.tag.startswith("G_"):
                seen[name] += 1
                visit(child, f"{path}/{name}[{seen[name]}]".lstrip("/"))
            else:
                out.append((f"{path} {name}", tuple(values(child))))

    visit(etree.fromstring(data), "")
    return out


def from_tree(root: Group) -> Flat:
    out: Flat = []
    for s in root.walk():
        pairs = []
        for path, places in s._slots.items():
            if re.match(r"[A-Z][0-9]{3}/", path):
                continue  # the same places are listed under the numbered composite
            pairs += [(place, f"{path}#{n}", s._at(place)) for n, place in enumerate(places, 1)]
        out.append((f"{s.group} {s.tag}", tuple((p, v) for _, p, v in sorted(pairs) if v is not None)))
    return out


def differences(ours: Flat, theirs: Flat) -> list[str]:
    """Every deviation as one line: position, value in the TXT, value in the XML."""
    out = []
    match = SequenceMatcher(None, [k for k, _ in ours], [k for k, _ in theirs], autojunk=False)
    for op, a1, a2, b1, b2 in match.get_opcodes():
        if op != "equal":
            out += [f"only TXT: {k.strip()} {dict(v)}" for k, v in ours[a1:a2]]
            out += [f"only XML: {k.strip()} {dict(v)}" for k, v in theirs[b1:b2]]
            continue
        for (key, mine), (_, other) in zip(ours[a1:a2], theirs[b1:b2], strict=True):
            a, b = dict(mine), dict(other)
            out += [f"{key.strip()} {p}: TXT {a.get(p)!r} XML {b.get(p)!r}"
                    for p in dict.fromkeys([*a, *b]) if a.get(p) != b.get(p)]
    return out
