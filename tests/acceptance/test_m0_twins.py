"""M0-3: the official D.14B samples against their UBL twins, value by value.

The answer key is outside our code: the UBL twins, read by tests/support/ubl_reader.py, plus the differences
between the files in twin_differences.yaml. The first tests check that key against the two raw files.
"""

from decimal import Decimal, InvalidOperation
from functools import cache
from pathlib import Path

import pytest
import yaml
from tests.support import edifact_raw
from tests.support.ubl_reader import read_ubl, read_ubl_lines

from invoic_check.model import Status
from invoic_check.paths import vendor_dir

# Samples that must map completely. Later units extend it (up to 1-9) together with `scope` in the YAML.
SAMPLES_M0 = [1, 2, 3, 4, 5, 6, 7, 9]  # sample 8 has an undecodable byte (ruling 20)
SAMPLES_LATER = [n for n in range(1, 10) if n not in SAMPLES_M0]
ALL = range(1, 10)

KEY = yaml.safe_load(Path(__file__).with_name("twin_differences.yaml").read_text("utf-8"))["samples"]
# Amounts, prices, quantities, percentages: compared as Decimal. All other terms as exact text.
NUMERIC = {
    f"BT-{n}"
    for n in (
        92,
        93,
        94,
        96,
        99,
        100,
        101,
        103,
        *range(106, 118),
        119,
        129,
        131,
        136,
        137,
        138,
        141,
        142,
        143,
        146,
        147,
        148,
        149,
        152,
    )
}
WITH_TARGET = {Status.ONE_TO_ONE, Status.DIFFERENT_FORM}


def edifact(n: int) -> bytes:
    return (vendor_dir() / f"en16931/edifact/examples/EDIFACT_EXAMPLE{n}.TXT").read_bytes()


def twin_path(n: int) -> Path:
    return vendor_dir() / f"en16931/ubl/examples/ubl-tc434-example{n}.xml"


def comparable(path: str, value: str):
    if path.rsplit("/")[-1] in NUMERIC:
        try:
            return Decimal(value)
        except InvalidOperation:
            pass
    return value


def side(path: str, entry: dict | None, value_key: str):
    """(value, attrs) of one side of a listed difference, or None if the file does not have the term."""
    if entry is None:
        return None
    return comparable(path, entry.get("target", entry[value_key])), entry.get("attrs", {})


def map_bytes(data: bytes):
    from invoic_check.edifact.tree import parse
    from invoic_check.mapping.engine import map_message

    messages = parse(data)
    assert len(messages) == 1
    return map_message(messages[0])


@cache
def mapped(n: int):
    return map_bytes(edifact(n))


def targets(inv, exact: bool = False) -> dict:
    """path -> (value, attrs) of all findings with a target. `currency` is optional (docs/PATHS.md)."""
    found = {}
    for f in inv.findings:
        if f.target is not None:
            attrs = {k: v for k, v in f.attrs.items() if k != "currency"}
            found[f.path] = (f.target if exact else comparable(f.path, f.target), attrs)
    return found


# --- the answer key, checked against the raw files
@pytest.mark.parametrize("n", ALL)
def test_each_listed_difference_has_evidence_in_both_files(n):
    """Catches an invented, misplaced or no longer true entry in twin_differences.yaml."""
    segments = edifact_raw.segments(edifact(n))
    twin, lines = read_ubl_lines(twin_path(n))
    entries = KEY[n]["differences"]
    assert len({d["path"] for d in entries}) == len(entries), "path listed twice"
    assert KEY[n]["scope"] == ("m0" if n in SAMPLES_M0 else "later")
    for d in entries:
        path, e, u = d["path"], d["edifact"], d["ubl"]
        assert d["reason"].strip(), path
        if e:
            segment = segments[e["segment"] - 1]
            assert segment[0] == [e["tag"]], path
            assert e["raw"] in edifact_raw.components(segment), path
        if u:
            assert twin[path] == (u["value"], u.get("attrs", {})), path
            assert lines[path] == u["line"], path
        else:
            assert path not in twin, path
        assert side(path, e, "raw") != side(path, u, "value"), f"{path} is no difference"


def test_sample_3_payable_amount_is_explained():
    """1125 against 2005.00: catches an explanation that does not follow from the figures in the two files."""
    segments = edifact_raw.segments(edifact(3))
    moa = {}
    for s in segments:
        if s[0] == ["MOA"]:
            moa.setdefault(s[1][0], []).append(Decimal(s[1][1]))
    twin = {p: v for p, (v, _) in read_ubl(twin_path(3)).items()}
    d = {p: Decimal(v) for p, v in twin.items() if p in NUMERIC or p.rsplit("/")[-1] in NUMERIC}
    # EDIFACT: one line 800 + freight 100 = 900; 25 % = 225; 1125 to pay
    assert sum(s[0] == ["LIN"] for s in segments) == 1
    assert (moa["203"], moa["23"], moa["389"], moa["176"], moa["9"]) == ([800], [100], [900], [225], [1125])
    assert moa["203"][0] + moa["23"][0] + moa["176"][0] == moa["9"][0]
    # Twin: the same and a second line, 800 at 10 %
    assert (d["BG-25[2]/BT-131"], d["BG-25[2]/BG-30/BT-152"], d["BG-23[2]/BT-117"]) == (800, 10, 80)
    assert d["BG-25[1]/BT-131"] + d["BG-25[2]/BT-131"] + d["BG-21[1]/BT-99"] + d["BG-22/BT-110"] == 2005
    assert d["BG-22/BT-115"] - moa["9"][0] == d["BG-25[2]/BT-131"] + d["BG-23[2]/BT-117"] == 880
    assert "1125" in KEY[3]["explanation"] and "2005.00" in KEY[3]["explanation"]


# --- our mapping against the key
def check_against_twin(n: int) -> None:
    ours = targets(mapped(n))
    twin = {p: (comparable(p, v), a) for p, (v, a) in read_ubl(twin_path(n)).items()}
    listed = {
        d["path"]: (side(d["path"], d["edifact"], "raw"), side(d["path"], d["ubl"], "value"))
        for d in KEY[n]["differences"]
    }
    actual = {p: (ours.get(p), twin.get(p)) for p in ours.keys() | twin.keys() if ours.get(p) != twin.get(p)}
    unlisted = {p: v for p, v in actual.items() if p not in listed}
    gone = {p: v for p, v in listed.items() if p not in actual}
    other = {p: (actual[p], listed[p]) for p in actual.keys() & listed.keys() if actual[p] != listed[p]}
    assert not unlisted, f"differences (ours, twin) that nobody listed: {unlisted}"
    assert not gone, f"listed differences that do not occur: {gone}"
    assert not other, f"differences with other values than listed (actual, listed): {other}"


@pytest.mark.parametrize("n", SAMPLES_M0)
def test_targets_equal_twin_except_listed_differences(n):
    """Catches a wrong, missing, extra or misplaced value, or one taken from the twin."""
    check_against_twin(n)


@pytest.mark.parametrize("n", SAMPLES_LATER)
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="target of a later unit; when it passes, move the sample to SAMPLES_M0",
)
def test_later_samples(n):
    """Strict: a sample that starts to pass fails here until it is moved to SAMPLES_M0. A crash fails too."""
    check_against_twin(n)


@pytest.mark.parametrize("n", SAMPLES_M0)
def test_paths_are_unique(n):
    """Catches two findings for one place, of which a report or the UBL would show only one."""
    paths = [f.path for f in mapped(n).findings]
    assert len(paths) == len(set(paths))
    assert all(f.path.rsplit("/")[-1].split("[")[0] == f.term for f in mapped(n).findings)


@pytest.mark.parametrize("n", SAMPLES_M0)
def test_status_target_and_note_fit_together(n):
    """Catches a changed value passed off as one_to_one, a guess in an open finding, a missing note."""
    for f in mapped(n).findings:
        if f.status is Status.ONE_TO_ONE:
            same_element = [s.raw for s in f.sources if s.element == f.sources[0].element]
            assert same_element and set(same_element) == {f.target}, f
        else:
            assert f.note.strip(), f"no note: {f}"
        assert (f.target is not None) == (f.status in WITH_TARGET), f
        if f.target is not None and not f.added_by_tool:
            assert f.sources, f"value without a source: {f}"
        assert not f.added_by_tool, f"the samples state everything themselves, also BT-24: {f}"


@pytest.mark.parametrize("n", SAMPLES_M0)
def test_every_source_stands_in_the_file(n):
    """Catches wrong segment numbers, tags, offsets and altered raw text."""
    data = edifact(n)
    segments = edifact_raw.segments(data)
    sources = [(f.path, s) for f in mapped(n).findings for s in f.sources]
    assert sources
    for path, s in sources:
        segment = segments[s.segment - 1]
        assert segment[0] == [s.tag], (path, s)
        if s.element == "object":
            assert s.raw == edifact_raw.object_summary(segments, s.segment), (path, s)
            assert data[s.offset :].startswith(segments[s.segment][1][0].encode()), (path, s)
            continue
        assert s.raw in edifact_raw.components(segment), (path, s)
        assert data[s.offset : s.offset + len(s.tag) + 1] == s.tag.encode() + b"+", (path, s)


@pytest.mark.parametrize("n", SAMPLES_M0)
def test_listed_differences_come_from_the_listed_segment(n):
    """Catches a right value with a wrong origin."""
    segments = edifact_raw.segments(edifact(n))
    for d in KEY[n]["differences"]:
        if d["edifact"]:
            origin = (d["edifact"]["segment"], d["edifact"]["raw"])
            if d["edifact"]["tag"] == "(object)":  # evidence names the UNO segment and the object's hash
                origin = (origin[0] - 1, edifact_raw.object_summary(segments, origin[0] - 1))
            found = mapped(n).at(d["path"])
            assert found is not None, d["path"]
            assert origin in {(s.segment, s.raw) for s in found.sources}, d


@pytest.mark.parametrize("n", SAMPLES_M0)
def test_changed_digit_changes_exactly_one_finding(n):
    """Catches values that are computed, copied from elsewhere or hard-coded, not read from their segment."""
    data = edifact(n)
    base = {f.path: (f.status, f.target) for f in mapped(n).findings}
    tried, recoded = 0, set()
    for number, segment in enumerate(edifact_raw.segments(data), 1):
        if segment[0][0] not in ("MOA", "PRI", "QTY"):
            continue
        old = segment[1][1]
        new = old[:-1] + str((int(old[-1]) + 1) % 10)
        after = {
            f.path: (f.status, f.target)
            for f in map_bytes(edifact_raw.replace(data, number, old, new)).findings
        }
        changed = {p for p in base.keys() | after.keys() if base.get(p) != after.get(p)}
        element = {"MOA": "C516/5004", "PRI": "C509/5118", "QTY": "C186/6060"}[segment[0][0]]
        origin = {
            f.path
            for f in mapped(n).findings
            if any((s.segment, s.element.split("#")[0], s.raw) == (number, element, old) for s in f.sources)
        }
        assert len(origin) == 1, f"segment {number} {segment}: read by {origin}"
        assert changed == origin, f"segment {number} {segment} -> {new}: changed {changed}"
        path = origin.pop()
        assert after[path] == (base[path][0], new)
        if base[path][0] is not Status.ONE_TO_ONE:
            recoded.add((n, number, path))
        tried += 1
    # sample 1: 20 lines x (MOA, PRI, QTY) + 5 totals + 2 x 2 VAT amounts; sample 4: 3 lines x 3 + 5 + 4
    # all others: MOA, PRI and QTY segments counted with grep in the raw file
    assert tried == {1: 69, 2: 36, 3: 12, 4: 18, 5: 32, 6: 18, 7: 12, 9: 10}[n]
    # samples 2 and 5 code a line charge (ALC+C) with MOA 204, allowance amount; all others are one_to_one
    charge = "BG-25[1]/BG-28[1]/BT-141"
    assert recoded == {2: {(2, 70, charge)}, 5: {(5, 96, charge)}}.get(n, set())


# --- our UBL
@pytest.mark.parametrize("n", SAMPLES_M0)
def test_written_ubl_reads_back_as_the_findings(n):
    """Catches a UBL writer that drops, invents, reorders or reformats a value."""
    from invoic_check.ubl import to_ubl

    assert read_ubl(to_ubl(mapped(n))) == targets(mapped(n), exact=True)


# Defects of the official EDIFACT files themselves; the twins fill these gaps, we must not (ruling 36).
SAMPLE_DEFECTS = {
    2: ["BR-CO-09"] * 3,  # three VAT IDs without country prefix
    5: ["BR-61", "UBL-DT-06", "UBL-DT-07"],  # credit transfer without account; object without type and name
    6: ["BR-CO-09"],  # the seller's VAT ID without country prefix
    7: ["BR-CO-14", "BR-CO-15"],  # no total VAT amount
}


def test_sample_defects_stand_in_the_raw_files():
    """Catches a rule failure of our own blamed on the sample."""
    raw = {n: edifact_raw.segments(edifact(n)) for n in SAMPLE_DEFECTS}

    def of(n, tag, *start):
        return [s for s in raw[n] if s[0] == [tag] and s[1][: len(start)] == list(start)]

    for n, count in ((2, 3), (6, 1)):
        ids = [s[1][1] for s in of(n, "RFF", "VA")]
        assert len(ids) == count and all(i[:2].isdigit() for i in ids)
    assert [s[1] for s in of(5, "PAI")] == [["", "", "58"]]
    assert [s[1] for s in raw[5] if s[0] == ["FII"]] == [["BI"]]  # only the buyer's account
    assert [s[1:4] for s in of(5, "UNO")] == [[["P1"], ["1", "sales slip"], ["13", ""]]]
    assert of(7, "MOA", "9") and not of(7, "MOA", "176")


@pytest.mark.parametrize("n", SAMPLES_M0)
def test_written_ubl_fails_only_rules_the_sample_itself_breaks(n):
    """Catches invalid UBL, and a gap of the file silently filled (unmodified official rules)."""
    from invoic_check.rules import check_ubl
    from invoic_check.ubl import to_ubl

    fatal = [h.rule for h in check_ubl(to_ubl(mapped(n))) if h.severity == "fatal"]
    assert sorted(fatal) == SAMPLE_DEFECTS.get(n, [])
