"""M0-4: one invented D.01B invoice end to end: findings, UBL, official rules, verdict, JSON, HTML, CSV.

Answer key: d01b_good.expected.yaml, made by hand. The arithmetic of examples/d01b_good.edi:

    line 1    4 x 189.90              =   759.60   19 %
    line 2  500 x  48.00 per 100      =   240.00   19 %
    line 3   10 x  36.50              =   365.00    7 % (book)
    sum of the lines (MOA 79)         =  1364.60
    allowance 5 % of 759.60 + 240.00 = 999.60      =    49.98   19 %
    net 19 %: 999.60 - 49.98          =   949.62   tax 180.4278 -> 180.43
    net  7 %:                             365.00   tax              25.55
    net total 1364.60 - 49.98         =  1314.62   tax 180.43 + 25.55 = 205.98
    gross and amount due 1314.62 + 205.98          =  1520.60

Output format this file expects of the CLI (docs/ARCHITECTURE.md names the files, not their inside):
    JSON  {"disclaimer": str, "invoices": [{"message_ref", "directory", "verdict", "warnings": [str],
          "rules_error", "checks": [LegalCheck fields], "rule_hits": [RuleHit fields],
          "findings": [Finding fields, "sources": [Source fields]]}]}
    HTML  one element per invoice with the attribute data-verdict="extractable" (or the other verdicts), whose
          text shows the verdict
    CSV   , or ; as delimiter, UTF-8, one row per finding and source
Verdict contributions of LegalCheck.result: "extractable" also when the check does not apply.
"""

import csv
import io
import json
import os
import re
import subprocess
import sys
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path

import pytest
import yaml
from lxml import html
from tests.support import edifact_raw
from tests.support.ubl_reader import read_ubl

from invoic_check.model import LegalCheck, Status, Verdict

ROOT = Path(__file__).parents[2]
GOOD = ROOT / "examples" / "d01b_good.edi"
KEY = yaml.safe_load(Path(__file__).with_name("d01b_good.expected.yaml").read_text("utf-8"))
STATUS = {1: Status.ONE_TO_ONE, "D": Status.DIFFERENT_FORM}
OPEN = {Status.CONFLICTING, Status.AMBIGUOUS, Status.FREE_TEXT_ONLY}
OK, NE, NP = Verdict.EXTRACTABLE, Verdict.NOT_EXTRACTABLE, Verdict.NEEDS_PERSON

# Places (tag, element, component; from 1) that only say what the value beside them is, or that carry control
# data without a business term. Everything else in the message is a value and must be used or warned about.
STRUCTURE = {
    ("BGM", 3, 1): "1225 = 9, original",
    ("DTM", 1, 1): "2005",
    ("DTM", 1, 3): "2379",
    ("RFF", 1, 1): "1153",
    ("NAD", 1, 1): "3035",
    ("NAD", 2, 3): "3055",
    ("FII", 1, 1): "3035",
    ("CTA", 1, 1): "3139",
    ("COM", 1, 2): "3155",
    ("CUX", 1, 1): "6347",
    ("CUX", 1, 3): "6343 = 4, invoicing currency",
    ("PAT", 1, 1): "4279 = 3, fixed date, which is the DTM 13 after it",
    ("ALC", 1, 1): "5463",
    ("PCD", 1, 1): "5245",
    ("MOA", 1, 1): "5025",
    ("TAX", 1, 1): "5283",
    ("TAX", 2, 1): "5153",
    ("LIN", 3, 2): "7143",
    ("PIA", 1, 1): "4347",
    ("PIA", 2, 2): "7143",
    ("IMD", 1, 1): "7077",
    ("QTY", 1, 1): "6063",
    ("PRI", 1, 1): "5125",
    ("CNT", 1, 1): "6069",
    ("CNT", 1, 2): "6066, number of lines, a control total",
    ("UNS", 1, 1): "0081",
}


# --- helpers
def raw_segments(data: bytes) -> list[list[list[str]]]:
    """[segment][element][component], tag first; index 0 is segment 1 (UNB). Independent of src/."""
    una = b"UNA:+.? '\n"
    assert data.startswith(una)
    body = data[len(una) :].decode("latin-1")
    return [
        [
            [edifact_raw.release(c) for c in edifact_raw.split(e, ":")]
            for e in edifact_raw.split(s.strip(), "+")
        ]
        for s in edifact_raw.split(body, "'")
        if s.strip()
    ]


def good() -> bytes:
    return GOOD.read_bytes()


def edit(*changes: tuple[str, str]) -> bytes:
    """The good file with exact text changes, each of which must hit exactly once; UNT is counted again.

    So a variant has the one intended fault and not a wrong segment count on top.
    """
    text = good().decode("latin-1")
    for old, new in changes:
        assert text.count(old) == 1, f"{old!r} occurs {text.count(old)} times"
        text = text.replace(old, new)
    count = len(re.findall(r"(?m)^(?!UNA|UNB|UNZ)[A-Z]{3}\+", text))
    text, hits = re.subn(r"UNT\+\d+\+", f"UNT+{count}+", text)
    assert hits == 1
    return text.encode("latin-1")


def check(data: bytes | Path):
    from invoic_check.pipeline import check_file

    results = check_file(data)
    assert len(results) == 1
    return results[0]


@cache
def good_result():
    return check(good())


def checks_by_key(result) -> dict[str, LegalCheck]:
    assert len({c.key for c in result.checks}) == len(result.checks), "a check occurs twice"
    return {c.key: c for c in result.checks}


def run_cli(*args, offline: bool = False) -> subprocess.CompletedProcess:
    command = [sys.executable, "-m", "invoic_check.cli", *map(str, args)]
    if offline:
        code = (
            "import runpy, socket, sys\n"
            "def refuse(*a, **k): raise RuntimeError('network access attempted')\n"
            "socket.socket.connect = socket.socket.connect_ex = refuse\n"
            "socket.create_connection = socket.getaddrinfo = refuse\n"
            f"sys.argv = {['invoic-check', *map(str, args)]!r}\n"
            "runpy.run_module('invoic_check.cli', run_name='__main__')\n"
        )
        command = [sys.executable, "-c", code]
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(command, capture_output=True, encoding="utf-8", env=env, cwd=ROOT, timeout=120)


def outputs(tmp_path: Path, data: bytes, name: str = "invoice") -> tuple[dict, str, list[dict]]:
    """Run the CLI on this file; its JSON, HTML and CSV."""
    source, out = tmp_path / f"{name}.edi", tmp_path / "out"
    source.write_bytes(data)
    run = run_cli(source, "--out", out)
    assert run.returncode == 0, run.stderr
    return read_outputs(out, name)


def read_outputs(out: Path, name: str) -> tuple[dict, str, list[dict]]:
    text = (out / f"{name}.csv").read_bytes().decode("utf-8-sig")  # keeps line breaks inside cells
    header = text.splitlines()[0]
    rows = list(csv.DictReader(io.StringIO(text, newline=""), delimiter=";" if ";" in header else ","))
    return (
        json.loads((out / f"{name}.json").read_text("utf-8")),
        (out / f"{name}.html").read_text("utf-8"),
        rows,
    )


def squeeze(text: str) -> str:
    return " ".join(text.split())


# --- the example and the key themselves (these pass without any of our code)
def test_key_stands_in_the_file():
    """Catches a wrong segment number or raw value in the hand-made key."""
    segments = raw_segments(good())
    for path, (target, status, number, _, *raw) in KEY["findings"].items():
        assert (raw[0] if raw else target) in edifact_raw.components(segments[number - 1]), path
        assert not (raw and status == 1), path
    for number, value in KEY["warned"].items():
        assert value in edifact_raw.components(segments[number - 1])


def test_example_counts_and_sums():
    """Catches an example that is itself wrong, so that a verdict on it would prove nothing."""
    segments = raw_segments(good())
    tags = [s[0][0] for s in segments]
    assert segments[-2][1:] == [[str(tags.index("UNT") - tags.index("UNH") + 1)], ["1"]]
    assert segments[-1][1:] == [["1"], ["REF0000417"]]
    v = {p: Decimal(k[0]) for p, k in KEY["findings"].items() if re.fullmatch(r"[\d.]+", k[0])}
    cent = Decimal("0.01")
    lines = [v[f"BG-25[{n}]/BT-131"] for n in (1, 2, 3)]
    for n in (1, 2, 3):
        g = f"BG-25[{n}]"
        price = v[f"{g}/BG-29/BT-146"] / v.get(f"{g}/BG-29/BT-149", 1)
        assert v[f"{g}/BT-129"] * price == v[f"{g}/BT-131"]
    assert sum(lines) == v["BG-22/BT-106"]
    assert v["BG-20[1]/BT-93"] == lines[0] + lines[1]
    assert v["BG-20[1]/BT-93"] * v["BG-20[1]/BT-94"] / 100 == v["BG-20[1]/BT-92"] == v["BG-22/BT-107"]
    assert v["BG-23[1]/BT-116"] == lines[0] + lines[1] - v["BG-20[1]/BT-92"]
    assert v["BG-23[2]/BT-116"] == lines[2]
    for n in (1, 2):
        tax = v[f"BG-23[{n}]/BT-116"] * v[f"BG-23[{n}]/BT-119"] / 100
        assert tax.quantize(cent, ROUND_HALF_UP) == v[f"BG-23[{n}]/BT-117"]
    assert v["BG-22/BT-109"] == v["BG-22/BT-106"] - v["BG-22/BT-107"]
    assert v["BG-22/BT-110"] == v["BG-23[1]/BT-117"] + v["BG-23[2]/BT-117"]
    assert v["BG-22/BT-112"] == v["BG-22/BT-115"] == v["BG-22/BT-109"] + v["BG-22/BT-110"]


def test_example_fits_the_directory():
    """Catches segments out of order, elements in the wrong place and codes D.01B does not have."""
    from invoic_check.edifact.directory import load_directory
    from invoic_check.edifact.tree import parse

    (message,) = parse(good())
    assert (message.directory, message.association, message.problems) == ("D01B", "", [])
    directory = load_directory("D01B")
    coded = (
        "1001 1153 1225 2005 2379 3035 3055 3139 3155 4279 4451 4461 5025 5125 5189 5245 5283 5305 5463 "
        "6063 6069 6343 6347 7077 7143 4347"
    )
    seen = set()
    for segment in message.root.walk():
        for path in directory.slots(segment.tag):
            element = path.rsplit("/")[-1]
            if element in coded.split() and "[" not in path:
                for _, value in segment.all(path):
                    seen.add(element)
                    assert directory.code(element, value), f"{segment}: {element} = {value}"
    assert seen == set(coded.split())


def test_legal_list_is_the_table_in_the_document():
    """Catches a row added to or removed from docs/LEGAL.md without a test."""
    text = (ROOT / "docs" / "LEGAL.md").read_text("utf-8")
    assert re.findall(r"(?m)^\| ([a-z_]+) \| §", text) == list(KEY["legal"])


# --- findings
def test_findings_equal_the_key():
    """Catches every wrong, missing, extra or misplaced value, a wrong status and a wrong attribute."""
    ours = {
        f.path: (f.target, f.status, {k: v for k, v in f.attrs.items() if k != "currency"})
        for f in good_result().invoice.findings
        if f.target is not None and not f.added_by_tool
    }
    key = {p: (k[0], STATUS[k[1]], KEY["attrs"].get(p, {})) for p, k in KEY["findings"].items()}
    assert ours == key


def test_sources_equal_the_key():
    """Catches a right value with a wrong origin. Further sources may only name codes in other elements."""
    inv = good_result().invoice
    for path, (target, _, number, element, *raw) in KEY["findings"].items():
        found = inv.at(path)
        assert found is not None, path
        value = raw[0] if raw else target
        same = {(s.segment, s.element, s.raw) for s in found.sources if s.raw == value}
        assert (number, element, value) in same, (path, found.sources)
        assert {s.segment for s in found.sources} == {number}, (path, found.sources)
        assert all(s.tag == raw_segments(good())[s.segment - 1][0][0] for s in found.sources), path


def test_form_of_the_findings():
    """Catches double paths, missing notes, guesses in open findings and unmarked constants."""
    inv = good_result().invoice
    paths = [f.path for f in inv.findings]
    assert len(paths) == len(set(paths))
    for f in inv.findings:
        assert f.path.rsplit("/")[-1].split("[")[0] == f.term, f
        read = {Status.ONE_TO_ONE, Status.DIFFERENT_FORM}
        with_target = {Status.NOT_APPLICABLE} if f.added_by_tool else read
        assert (f.target is not None) == (f.status in with_target), f
        assert f.status not in OPEN, f"nothing in the good file is open: {f}"
        assert f.status is Status.ONE_TO_ONE or f.note.strip(), f
    added = {f.path: f.target for f in inv.findings if f.added_by_tool}
    assert added == KEY["added_by_tool"]


def used_or_warned(result, data: bytes) -> list[str]:
    """Values of the message that are neither a source of a finding nor named in a warning."""
    used = {(s.segment, s.raw) for f in result.invoice.findings for s in f.sources}
    lost = []
    for number, segment in enumerate(raw_segments(data), 1):
        tag = segment[0][0]
        if tag in ("UNB", "UNH", "UNT", "UNZ"):
            continue
        for i, element in enumerate(segment[1:], 1):
            for j, value in enumerate(element, 1):
                if value and (tag, i, j) not in STRUCTURE and (number, value) not in used:
                    if not any(re.search(rf"\bsegment {number}\b", w) for w in result.invoice.warnings):
                        lost.append(f"segment {number} {tag}: {value}")
    return lost


def test_every_value_is_used_or_warned_about():
    """Catches silent loss. Warnings name the place as the parser's problems do: "segment 9"."""
    result = good_result()
    assert used_or_warned(result, good()) == []
    for number in KEY["warned"]:
        assert any(re.search(rf"\bsegment {number}\b", w) for w in result.invoice.warnings), number


def test_unknown_reference_is_warned_about():
    """Catches an unknown qualifier that is dropped silently (docs/ARCHITECTURE.md)."""
    data = edit(("RFF+AAK:", "RFF+ZZZ:SONDERFALL 4711'\nRFF+AAK:"))
    result = check(data)
    assert used_or_warned(result, data) == []
    assert any("4711" in w or "ZZZ" in w for w in result.invoice.warnings)


def test_changed_values_are_followed():
    """Catches values that are hard-coded for the example."""
    data = edit(
        ("RE-2028-00417", "X/99-1"),
        ("Jörg Beispielmann", "Änne Muster"),
        ("DTM+35:20280112", "DTM+35:20271230"),
    )
    new = {"BT-1": "X/99-1", "BG-4/BG-6/BT-41": "Änne Muster", "BG-13/BT-72": "2027-12-30"}
    before = {f.path: f.target for f in good_result().invoice.findings}
    after = {f.path: f.target for f in check(data).invoice.findings}
    assert after == {**before, **new}


def test_path_and_bytes_give_the_same_result():
    """Catches a pipeline that treats the two kinds of input differently."""
    a, b = check(GOOD), good_result()
    assert (a.verdict, a.checks, a.invoice, a.rule_hits, a.ubl) == (
        b.verdict,
        b.checks,
        b.invoice,
        b.rule_hits,
        b.ubl,
    )


# --- UBL and official rules
def test_ubl_reads_back_as_the_key():
    """Catches a UBL writer that drops, invents or reformats a value."""
    key = {p: (k[0], KEY["attrs"].get(p, {})) for p, k in KEY["findings"].items()}
    key |= {p: (v, {}) for p, v in KEY["added_by_tool"].items()}
    assert read_ubl(good_result().ubl) == key


def test_official_rules_pass():
    """Catches UBL that is no valid EN 16931 invoice, and rules that did not run."""
    from invoic_check.rules import check_ubl

    result = good_result()
    assert result.rules_error is None
    assert [h for h in result.rule_hits if h.severity == "fatal"] == []
    assert result.rule_hits == check_ubl(result.ubl)


# --- legal checks and verdict
def test_good_invoice_is_extractable():
    """Catches a legal row that is absent, wrongly applied, without its paragraph or without its evidence."""
    from invoic_check.legal import legal_checks
    from invoic_check.verdict import decide

    result = good_result()
    assert list(result.checks) == list(legal_checks(result.invoice))
    assert result.verdict is OK
    assert decide(result.checks) is OK
    found = checks_by_key(result)
    assert found.keys() == KEY["legal"].keys()
    for key, (paragraph, number, applies, paths) in KEY["legal"].items():
        c = found[key]
        assert (c.applies, c.result) == (applies, OK), c
        assert re.search(rf"§ ?{paragraph}\b", c.law) and "UStG" in c.law, c
        if number:  # § 14 (4) no. 6a, or paragraph 3 of § 14a, in German or English notation
            before = r"(Nr\.|no\.)" if paragraph == "14" else r"(Abs\.|\()"
            assert re.search(rf"{before} ?{number}\b", c.law), c
        assert set(paths) <= set(c.findings), c
        assert all(result.invoice.at(p) for p in c.findings), c
        assert c.reason.strip(), c


def test_decide():
    """not_extractable wins over needs_person (DECISIONS.md). Catches a wrong order and a pass by default."""
    from invoic_check.verdict import decide

    def one(result, applies=True):
        return LegalCheck("x", "§ 14 UStG", applies, result, (), "test")

    assert decide([one(OK), one(OK, False)]) is OK
    assert decide([one(OK), one(NP)]) is NP
    assert decide([one(NP), one(NE), one(OK)]) is NE
    assert decide([one(NE), one(NP)]) is NE
    assert decide([]) is not OK  # nothing was checked, so nothing was shown


SELLER = "NAD+SE+2099999000014::9++Musterwerk Büroausstattung GmbH+Erfundene Straße 12+Musterstädt++00815+DE'"
BUYER = "NAD+BY+2099999000021::9++Beispielhaus Söhne & Co. KG+Phantasieallee 5+Beispielhausen++00711+DE'"
LINE3 = "LIN+3++2099999100035:SRV'\nPIA+5+FB-0311:SA'\nIMD+F++:::Fachbuch Büroorganisation, 3. Auflage'\n"


def tax_off_by(cents: str) -> bytes:
    """Only the tax for 19 % is wrong; all totals follow it, so no second contradiction arises."""
    d = Decimal(cents)
    return edit(
        ("MOA+124:180.43", f"MOA+124:{Decimal('180.43') + d}"),
        ("MOA+176:205.98", f"MOA+176:{Decimal('205.98') + d}"),
        ("MOA+77:1520.60", f"MOA+77:{Decimal('1520.60') + d}"),
        ("MOA+9:1520.60", f"MOA+9:{Decimal('1520.60') + d}"),
    )


# name: (file, verdict, {legal check: result}, {path: status}); every other legal check must stay extractable.
# "R n" is a ruling in DECISIONS.md, "row" a row of the table in docs/LEGAL.md.
VARIANTS = {
    # Verdict rules: a required detail missing -> not_extractable; row invoice_number
    "no_invoice_number": (
        edit(("BGM+380+RE-2028-00417+9", "BGM+380++9")),
        NE,
        {"invoice_number": NE},
        {"BT-1": Status.MISSING},
    ),
    # Same rule; row supply_date: no BT-72, BT-73/74 or BT-134/135. The issue date is no substitute.
    "no_delivery_date": (
        edit(("DTM+35:20280112:102'\n", "")),
        NE,
        {"supply_date": NE},
        {"BG-13/BT-72": Status.MISSING},
    ),
    # Row seller_tax_id: neither BT-31 nor BT-32; the company register number (RFF XA) does not count
    "no_seller_vat_id": (
        edit(("RFF+VA:DE000012342'\n", "")),
        NE,
        {"seller_tax_id": NE},
        {"BG-4/BT-31": Status.MISSING},
    ),
    # Row seller_tax_id "BT-31 or BT-32"; verdict rules: an absent alternative is not_applicable
    "tax_number_instead_of_vat_id": (
        edit(("RFF+VA:DE000012342'", "RFF+FC:00/815/00001'")),
        OK,
        {},
        {"BG-4/BT-32": Status.ONE_TO_ONE},
    ),
    # Verdict rules: a party given only by GLN -> needs_person. The delivery party must not stand in for it.
    "buyer_only_gln": (
        edit((BUYER, "NAD+BY+2099999000021::9'")),
        NP,
        {"buyer_name_address": NP},
        {},
    ),
    # Verdict rules: conflicting -> not_extractable
    "two_delivery_dates": (
        edit(("DTM+35:20280112:102'", "DTM+35:20280112:102'\nDTM+35:20280113:102'")),
        NE,
        {"supply_date": NE},
        {"BG-13/BT-72": Status.CONFLICTING},
    ),
    # ARCHITECTURE: two sources with equal content give one finding with two sources
    "same_delivery_date_twice": (
        edit(("DTM+35:20280112:102'", "DTM+35:20280112:102'\nDTM+35:20280112:102'")),
        OK,
        {},
        {"BG-13/BT-72": Status.DIFFERENT_FORM},
    ),
    # R 13, row quantity_description: quantity without unit is ambiguous -> needs_person
    "quantity_without_unit": (
        edit(("QTY+47:4:H87", "QTY+47:4")),
        NP,
        {"quantity_description": NP},
        {"BG-25[1]/BT-130": Status.AMBIGUOUS},
    ),
    # Row seller_/buyer_name_address: "Street, city or post code missing: NE"
    "seller_street_missing": (
        edit((SELLER, SELLER.replace("Erfundene Straße 12", ""))),
        NE,
        {"seller_name_address": NE},
        {"BG-4/BG-5/BT-35": Status.MISSING},
    ),
    "buyer_street_missing": (
        edit((BUYER, BUYER.replace("Phantasieallee 5", ""))),
        NE,
        {"buyer_name_address": NE},
        {"BG-7/BG-8/BT-50": Status.MISSING},
    ),
    # Same rows: "Only the country missing: NP". It must not be derived from the VAT ID.
    "seller_country_missing": (edit((SELLER, SELLER[:-4] + "'")), NP, {"seller_name_address": NP}, {}),
    "buyer_country_missing": (edit((BUYER, BUYER[:-4] + "'")), NP, {"buyer_name_address": NP}, {}),
    # Row quantity_description: "Only an article number as description: NP" (PIA and GTIN are left)
    "only_article_number": (
        edit((LINE3, "LIN+3++2099999100035:SRV'\nPIA+5+FB-0311:SA'\n")),
        NP,
        {"quantity_description": NP},
        {},
    ),
    # Verdict rules: required and missing, with nothing else that names the goods
    "description_missing": (
        edit((LINE3, "LIN+3'\n")),
        NE,
        {"quantity_description": NE},
        {"BG-25[3]/BG-31/BT-153": Status.MISSING},
    ),
    # R 12: up to 0.02 passes. Counted from the rounded tax: 180.45 - 180.43 = 0.02, not 0.0222.
    "tax_off_by_0.02": (tax_off_by("0.02"), OK, {}, {}),
    # R 12: above 0.02 but inside the tolerance of BR-CO-17 (less than 1.00) is ambiguous -> needs_person
    "tax_off_by_0.50": (tax_off_by("0.50"), NP, {"rate_and_tax": NP}, {}),
    # R 12: beyond that tolerance is conflicting -> not_extractable
    "tax_off_by_50.00": (tax_off_by("50.00"), NE, {"rate_and_tax": NE}, {}),
    # Row net_per_rate: per rate BT-116 with BT-119; 7 % has none. Row rate_and_tax: its tax is missing too.
    "no_breakdown_for_7_percent": (
        edit(("TAX+7+VAT+++:::7+S'\nMOA+125:365.00'\nMOA+124:25.55'\n", "")),
        NE,
        {"net_per_rate": NE, "rate_and_tax": NE},
        {},
    ),
    # Verdict rules: a term VAT law does not require never changes the verdict (see also the rule test below)
    "no_due_date": (edit(("PAT+3'\nDTM+13:20280216:102'\n", "")), OK, {}, {}),
    "no_amount_due": (edit(("MOA+9:1520.60'\n", "")), OK, {}, {}),
    # Row supply_date: "despatch date only: ambiguous" -> needs_person
    "despatch_date_only": (
        edit(("DTM+35:20280112", "DTM+11:20280112")),
        NP,
        {"supply_date": NP},
        {"BG-13/BT-72": Status.AMBIGUOUS},
    ),
    # Verdict rules: conflicting -> not_extractable. Net for 19 % is 100.00 above lines less allowance; tax
    # (19 % of it) and all totals follow, so the only contradiction is with the lines.
    "net_contradicts_lines": (
        edit(
            ("MOA+125:949.62", "MOA+125:1049.62"),
            ("MOA+124:180.43", "MOA+124:199.43"),
            ("MOA+125:1314.62", "MOA+125:1414.62"),
            ("MOA+176:205.98", "MOA+176:224.98"),
            ("MOA+77:1520.60", "MOA+77:1639.60"),
            ("MOA+9:1520.60", "MOA+9:1639.60"),
        ),
        NE,
        {"net_per_rate": NE},
        {},
    ),
    # Verdict rules: if both occur, not_extractable wins
    "number_missing_and_unit_missing": (
        edit(("BGM+380+RE-2028-00417+9", "BGM+380++9"), ("QTY+47:4:H87", "QTY+47:4")),
        NE,
        {"invoice_number": NE, "quantity_description": NP},
        {"BT-1": Status.MISSING, "BG-25[1]/BT-130": Status.AMBIGUOUS},
    ),
}


@pytest.mark.parametrize("name", VARIANTS)
def test_variant(name):
    """Catches a fault that is overlooked, blamed on the wrong detail, or a value invented to fill the gap."""
    from invoic_check.verdict import decide

    data, verdict, failing, statuses = VARIANTS[name]
    result = check(data)
    found = checks_by_key(result)
    assert found.keys() == KEY["legal"].keys()
    assert {k: c.result for k, c in found.items() if c.result is not OK} == failing
    assert result.verdict is verdict
    assert decide(result.checks) is verdict
    for key in failing:
        assert found[key].applies and found[key].reason.strip()
    for path, status in statuses.items():
        f = result.invoice.at(path)
        assert f is not None and f.status is status, (path, f)
        assert (f.target is None) == (status not in (Status.ONE_TO_ONE, Status.DIFFERENT_FORM)), f
        assert status is Status.ONE_TO_ONE or f.note.strip(), f


@pytest.mark.parametrize(
    "name, gone",
    [
        ("buyer_only_gln", ["BG-7/BT-44", "BG-7/BG-8/BT-50", "BG-7/BG-8/BT-52", "BG-7/BG-8/BT-55"]),
        ("seller_country_missing", ["BG-4/BG-5/BT-40"]),
        ("buyer_country_missing", ["BG-7/BG-8/BT-55"]),
        ("only_article_number", ["BG-25[3]/BG-31/BT-153"]),
        ("no_due_date", ["BT-9", "BT-20"]),
        ("no_amount_due", ["BG-22/BT-115"]),
        ("no_breakdown_for_7_percent", ["BG-23[2]/BT-116", "BG-23[2]/BT-117"]),
    ],
)
def test_gaps_are_not_filled(name, gone):
    """Catches a default, a guess or a computed value where the file says nothing."""
    result = check(VARIANTS[name][0])
    assert [p for p in gone if result.invoice.value(p) is not None] == []


def test_two_equal_dates_keep_both_sources():
    """Catches a report that shows only one of two places."""
    f = check(VARIANTS["same_delivery_date_twice"][0]).invoice.at("BG-13/BT-72")
    assert (f.target, [s.segment for s in f.sources]) == ("2028-01-12", [5, 6])


def test_two_different_dates_show_both_values():
    f = check(VARIANTS["two_delivery_dates"][0]).invoice.at("BG-13/BT-72")
    assert [(s.segment, s.raw) for s in f.sources] == [(5, "20280112"), (6, "20280113")]


def test_rule_failure_does_not_change_the_verdict():
    """BR-15 wants the amount due (BT-115); no row of docs/LEGAL.md does. Catches mixing the two results.

    The missing due date cannot show this: BR-CO-25 is not in the official UBL rules at the pinned commit.
    """
    result = check(VARIANTS["no_amount_due"][0])
    assert "BR-15" in {h.rule for h in result.rule_hits if h.severity == "fatal"}
    assert result.verdict is OK


def test_net_total_contradicts_lines_reaches_the_rules():
    """Only MOA 125 of the whole invoice is wrong; both rates agree with the lines.

    The verdict for this case is not settled by docs/LEGAL.md (the breakdown carries the required detail) and
    is reported to the lead, not asserted. Certain is: the official rules see it. BR-CO-13 compares BT-109
    with the lines; BR-13 fails instead if the tool treats BT-109 as conflicting and leaves it out.
    """
    result = check(edit(("MOA+125:1314.62", "MOA+125:1414.62")))
    assert result.rules_error is None
    assert {h.rule for h in result.rule_hits if h.severity == "fatal"} & {"BR-CO-13", "BR-13"}


def test_undecodable_name_needs_a_person():
    """R 17 and 20: under UNOA the byte 0xFC has no meaning. Catches a silent Windows-1252 guess."""
    plain = (
        good()
        .decode("latin-1")
        .replace("Musterwerk Büroausstattung", "MARKE")
        .translate(
            str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"})
        )
    )
    assert plain.isascii() and plain.count("UNOC:3") == 1 and plain.count("++MARKE GmbH+") == 1
    data = plain.replace("UNOC:3", "UNOA:3").encode("ascii")
    data = data.replace(b"++MARKE GmbH+", b"++Musterwerk B\xfcro GmbH+")
    result = check(data)
    f = result.invoice.at("BG-4/BT-27")
    assert (f.status, f.target) == (Status.AMBIGUOUS, None)
    assert "ü" in f.note  # the likely reading, as a hint only
    assert {k: c.result for k, c in checks_by_key(result).items() if c.result is not OK} == {
        "seller_name_address": NP
    }
    assert result.verdict is NP


# --- command line and reports
@pytest.fixture(scope="module")
def good_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("good") / "new" / "out"  # does not exist yet
    return run_cli(GOOD, "--out", out, offline=True), out


def test_cli_writes_three_files_without_network(good_run):
    """Catches a crash, a wrong exit code, a wrong file name and any attempt to use the network."""
    run, out = good_run
    assert run.returncode == 0, run.stderr
    assert sorted(p.name for p in out.iterdir()) == ["d01b_good.csv", "d01b_good.html", "d01b_good.json"]


def test_json(good_run):
    """Catches a JSON that drops evidence or mixes the official rules into the verdict."""
    data, _, _ = read_outputs(good_run[1], "d01b_good")
    assert re.search("technical evidence, not tax advice", data["disclaimer"], re.I)
    (invoice,) = data["invoices"]
    result = good_result()
    assert (invoice["message_ref"], invoice["directory"], invoice["verdict"]) == ("1", "D01B", "extractable")
    assert invoice["warnings"] == result.invoice.warnings
    assert invoice["rules_error"] is None
    assert [h["rule"] for h in invoice["rule_hits"]] == [h.rule for h in result.rule_hits]
    assert [
        (c["key"], c["applies"], c["result"], c["law"], c["reason"], c["findings"]) for c in invoice["checks"]
    ] == [(c.key, c.applies, c.result, c.law, c.reason, list(c.findings)) for c in result.checks]
    findings = {f["path"]: f for f in invoice["findings"]}
    assert findings.keys() == {f.path for f in result.invoice.findings}
    for path, (target, status, number, element, *raw) in KEY["findings"].items():
        f = findings[path]
        assert (f["target"], f["status"]) == (target, STATUS[status]), path
        places = [(s["segment"], s["element"], s["raw"]) for s in f["sources"]]
        assert (number, element, raw[0] if raw else target) in places, path
    assert {p for p, f in findings.items() if f["added_by_tool"]} == set(KEY["added_by_tool"])


def test_csv(good_run):
    """Catches a control matrix without position, raw value or name of a term."""
    _, _, rows = read_outputs(good_run[1], "d01b_good")
    assert {"term", "name", "path", "segment", "element", "raw", "target", "status", "note"} <= rows[0].keys()
    by_path = {}
    for row in rows:
        by_path.setdefault(row["path"], []).append(row)
        assert row["term"] and row["name"].strip(), row
        assert row["status"] == Status.ONE_TO_ONE or row["note"].strip(), row
    assert by_path["BT-1"][0]["name"].lower() == "invoice number"  # name in rule BR-02
    for path, (target, status, number, element, *raw) in KEY["findings"].items():
        value = raw[0] if raw else target
        rows_here = [r for r in by_path[path] if (r["segment"], r["element"]) == (str(number), element)]
        assert len(rows_here) == 1, path
        row = rows_here[0]
        assert row["status"] == STATUS[status], path
        if value.startswith("+"):  # the phone number is neutralised, but still there
            assert value in row["raw"] and not row["raw"].startswith("+")
        else:
            assert (row["raw"], row["target"]) == (value, target), path
    for path in KEY["added_by_tool"]:
        assert "added by tool" in by_path[path][0]["note"].lower()


def test_html(good_run):
    """Catches a report without verdict, evidence, disclaimer or marks, or one that loads from elsewhere."""
    _, text, _ = read_outputs(good_run[1], "d01b_good")
    page = html.fromstring(text.encode("utf-8"), parser=html.HTMLParser(encoding="utf-8"))
    seen = squeeze(page.text_content())
    assert page.xpath("//@data-verdict") == ["extractable"]
    assert "extractable" in page.xpath("//*[@data-verdict]")[0].text_content().lower()
    assert re.search("technical evidence, not tax advice", seen, re.I)
    assert "added by tool" in seen.lower()
    for f in good_result().invoice.findings:
        for s in f.sources:
            assert squeeze(s.raw) in seen, f
    for w in good_result().invoice.warnings:
        assert squeeze(w) in seen
    links = page.xpath("//@src | //link/@href | //@action | //@background")
    assert [x for x in links if not x.startswith(("data:", "#"))] == []
    assert not re.search(r"@import|url\(\s*['\"]?(https?:)?//", text)


def test_report_shows_the_faults(tmp_path):
    """Catches a report that says not_extractable but not why."""
    data, text, rows = outputs(tmp_path, VARIANTS["two_delivery_dates"][0])
    (invoice,) = data["invoices"]
    assert invoice["verdict"] == "not_extractable"
    page = html.fromstring(text.encode("utf-8"), parser=html.HTMLParser(encoding="utf-8"))
    assert page.xpath("//@data-verdict") == ["not_extractable"]
    assert "conflicting" in page.text_content()
    raws = {r["raw"] for r in rows if r["path"] == "BG-13/BT-72" and r["status"] == "conflicting"}
    assert raws == {"20280112", "20280113"}


def test_html_is_escaped(tmp_path):
    """Catches script injection through an invoice value."""
    name = "<script>alert(4711)</script> & <b>Söhne</b>"
    data, text, _ = outputs(tmp_path, edit(("Beispielhaus Söhne & Co. KG", name)))
    names = {f["path"]: f["target"] for f in data["invoices"][0]["findings"]}
    assert names["BG-7/BT-44"] == name
    assert "<script>alert(4711)" not in text and "<b>Söhne" not in text
    page = html.fromstring(text.encode("utf-8"), parser=html.HTMLParser(encoding="utf-8"))
    scripts = page.xpath("//script")
    assert not [s for s in scripts if "4711" in (s.text or "")]
    for s in scripts:
        s.drop_tree()
    assert name in squeeze(page.text_content())


@pytest.mark.parametrize(
    "value", ["=HYPERLINK(1)", "+4711 GmbH", "-2+3 GmbH", "@SUM(1)", "=1;2", '=1,"2"', "\t=1+1", "\r=1+1"]
)
def test_csv_formulas_are_neutralised(tmp_path, value):
    """Catches a cell that a spreadsheet would run as a formula."""
    released = re.sub(r"([+:?'])", r"?\1", value)
    _, _, rows = outputs(tmp_path, edit(("Beispielhaus Söhne & Co. KG", released)))
    cells = [cell for row in rows for cell in row.values() if cell]
    assert [
        r
        for r in rows
        if r["path"] == "BG-7/BT-44"
        and value.strip() in r["raw"]
        # a line break in a name makes it ambiguous: no target (rulings 33 and 38)
        and (r["target"] == "" if "\r" in value else value.strip() in r["target"])
    ]
    number = re.compile(r"-\d+([.,]\d+)?")
    assert [c for c in cells if c[0] in "=+-@\t\r" and not number.fullmatch(c)] == []


def test_negative_numbers_stay_readable(tmp_path):
    """Catches neutralising that turns -365.00 into something else. A leading apostrophe is allowed."""
    _, _, rows = outputs(tmp_path, edit(("MOA+203:365.00", "MOA+203:-365.00")))
    (row,) = [r for r in rows if r["path"] == "BG-25[3]/BT-131" and r["element"] == "C516/5004#1"]
    assert row["raw"] in ("-365.00", "'-365.00") and row["target"] in ("-365.00", "'-365.00")


def assert_no_pass(out: Path) -> None:
    for path in out.rglob("*.json") if out.exists() else ():
        for invoice in json.loads(path.read_text("utf-8")).get("invoices", []):
            assert invoice["verdict"] != "extractable"


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n",
        b"\x00\xff" * 50,
        b"UNA:+.? 'UNB+UNOC:3+A+B+280117:0915+1'UNZ+0+1'",
    ],
    ids=["empty", "pdf", "binary", "no_message"],
)
def test_unreadable_file(tmp_path, content):
    """Catches a crash with a traceback, exit code 0, or a pass for a file nobody could read."""
    source, out = tmp_path / "broken.edi", tmp_path / "out"
    source.write_bytes(content)
    run = run_cli(source, "--out", out)
    assert run.returncode == 2, run.stderr
    assert "broken.edi" in run.stderr and "Traceback" not in run.stderr
    assert "extractable" not in run.stdout
    assert_no_pass(out)


def test_file_that_does_not_exist(tmp_path):
    run = run_cli(tmp_path / "nowhere.edi", "--out", tmp_path / "out")
    assert run.returncode == 2
    assert "nowhere.edi" in run.stderr and "Traceback" not in run.stderr
    assert_no_pass(tmp_path / "out")


@pytest.mark.parametrize("old, new", [("INVOIC:D:01B", "ORDERS:D:01B"), ("INVOIC:D:01B", "INVOIC:D:99Z")])
def test_other_message_never_passes(tmp_path, old, new):
    """Catches a pass for a message or directory that was not interpreted. The exit code is left open."""
    source, out = tmp_path / "other.edi", tmp_path / "out"
    source.write_bytes(edit((old, new)))
    run = run_cli(source, "--out", out)
    assert "Traceback" not in run.stderr
    assert run.returncode == 2 or (out / "other.json").exists()
    assert_no_pass(out)
