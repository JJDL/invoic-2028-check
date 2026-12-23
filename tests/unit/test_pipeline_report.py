import csv
import io
import json
import re
from pathlib import Path

import pytest
from tests.unit.invoices import invoice

from invoic_check import cli, pipeline
from invoic_check.model import Finding, RuleHit, Status, Verdict
from invoic_check.report import csv_matrix, html_report, json_report
from invoic_check.rules import RulesError

UNB, UNZ = b"UNB+UNOC:3+A+B+270301:1200+1'", b"UNZ+1+1'"
INVOIC = b"UNH+1+INVOIC:D:01B:UN'BGM+380+R-1'UNT+3+1'"
ORDERS = b"UNH+3+ORDERS:D:01B:UN'BGM+220+1'UNT+3+3'"
EVIL = "=cmd|' /C calc'!A0"


@pytest.fixture
def stub(monkeypatch):
    """Stands in for the mapper, the UBL writer and the official rules."""
    def install(inv=None, mapper=None, writer=None, rules=None):
        monkeypatch.setattr(pipeline, "map_message", mapper or (lambda message: inv or invoice()))
        monkeypatch.setattr(pipeline, "to_ubl", writer or (lambda i: b"<Invoice/>"))
        monkeypatch.setattr(pipeline, "check_ubl", rules or (lambda xml: []))
    install()
    return install


def fail(exc):
    def raiser(*_):
        raise exc
    return raiser


def one(data=UNB + INVOIC + UNZ):
    [result] = pipeline.check_file(data)
    return result


def rows(results):
    text = csv_matrix(results)
    assert text.startswith("\ufeff")
    return list(csv.DictReader(io.StringIO(text[1:], newline=""), delimiter=";"))


def test_missing_optional_and_added_terms(stub):
    inv = invoice({"BT-1": None})
    inv.findings.append(Finding("BT-10", "BT-10", Status.MISSING, note="x"))
    stub(inv)
    r = one()
    assert r.verdict is Verdict.NOT_EXTRACTABLE and r.ubl == b"<Invoice/>"
    assert r.invoice.at("BT-1").status is Status.MISSING and "Invoice number" in r.invoice.at("BT-1").note
    for path in ("BT-10", "BT-13", "BG-21[1]/BT-99"):
        assert (
            r.invoice.at(path).status is Status.NOT_APPLICABLE and "not required" in r.invoice.at(path).note
        )
    added = r.invoice.at("BG-2/BT-24")
    assert added.added_by_tool and added.target and added.status is Status.NOT_APPLICABLE
    assert not r.invoice.all("BT-4")    # the number exists in no source file
    assert len({f.path for f in r.invoice.findings}) == len(r.invoice.findings)
    stub(invoice({"BG-2/BT-24": "urn:own"}))
    assert not one().invoice.at("BG-2/BT-24").added_by_tool


@pytest.mark.parametrize("broken,text", [
    ({"rules": fail(RulesError("refused"))}, "refused"), ({"rules": fail(RuntimeError("boom"))}, "boom"),
    ({"writer": fail(ValueError("no place"))}, "no place")])
def test_ubl_or_rules_failure_is_shown_and_only_a_missing_ubl_changes_the_verdict(stub, broken, text):
    stub(**broken)
    r = one()
    assert text in r.rules_error
    assert r.verdict is (Verdict.NEEDS_PERSON if "writer" in broken else Verdict.EXTRACTABLE)
    assert [c.key for c in r.checks[19:]] == (["invoice_written"] if "writer" in broken else [])
    html = html_report([r])
    assert "could not run" in html and text in html and "none failed" not in html
    assert text in json.loads(json_report([r]))["invoices"][0]["rules_error"]


def test_other_messages_and_broken_ones_are_not_checked_but_hide_nothing(stub):
    def mapper(message):
        if message.ref == "2":
            raise KeyError("D97A")
        return invoice()
    stub(mapper=mapper)
    results = pipeline.check_file(UNB + INVOIC + INVOIC.replace(b"+1+INV", b"+2+INV").replace(b"3+1", b"3+2")
                                  + ORDERS + b"UNZ+3+1'")
    assert [r.verdict for r in results] == [Verdict.EXTRACTABLE, None, None]
    assert "D01B" in results[1].error and "ORDERS" in results[2].error and not results[2].checks
    assert html_report(results).count("Verdict: not checked") == 2
    assert len([row for row in rows(results) if "not checked" in row["note"]]) == 2
    assert all(i["rules_error"] for i in json.loads(json_report(results))["invoices"][1:])


def test_an_unknown_directory_is_not_checked(stub):
    r = one(UNB + INVOIC.replace(b"01B", b"99Z") + UNZ)
    assert r.verdict is None and "D99Z" in r.error


def test_a_fault_in_the_checks_is_not_blamed_on_the_directory(stub, monkeypatch):
    monkeypatch.setattr(pipeline, "legal_checks", fail(KeyError("x")))
    assert one().verdict is None and "could not be checked" in one().error


def test_csv_has_a_row_per_source_and_no_formulas(stub):
    inv = invoice({"BT-1": EVIL, "BG-22/BT-109": "-12.50", "BG-4/BG-6/BT-42": "+49 1", "BT-10": "-1+1"})
    inv.at("BT-1").sources *= 2
    stub(inv)
    table = rows([one()])
    assert tuple(table[0]) == (
        "invoice",
        "verdict",
        "term",
        "name",
        "path",
        "segment",
        "element",
        "raw",
        "target",
        "status",
        "note",
        "required_by_law",
        "added_by_tool",
        "notice",
    )
    by_term = {row["term"]: row for row in table}
    assert [row["term"] for row in table].count("BT-1") == 2
    assert by_term["BT-1"]["raw"] == by_term["BT-1"]["invoice"] == "'" + EVIL
    assert by_term["BT-109"]["target"] == "-12.50"
    assert by_term["BT-42"]["target"] == "'+49 1" and by_term["BT-10"]["target"] == "'-1+1"
    assert by_term["BT-1"]["required_by_law"] == "yes" and by_term["BT-10"]["required_by_law"] == "no"
    assert by_term["BT-24"]["added_by_tool"] == "yes" and "added by tool" in by_term["BT-24"]["note"]


def test_html_escapes_is_self_contained_and_ordered(stub):
    stub(invoice({"BT-1": "<script>alert(1)</script>", "BG-13/BT-72": None}),
         rules=lambda xml: [RuleHit("BR-CO-16", "fatal", "/Invoice", "text <b>")])
    html = html_report([one()], "a<b>.edi")
    assert (
        "<script" not in html
        and "&lt;script&gt;" in html
        and "a&lt;b&gt;.edi" in html
        and "text &lt;b&gt;" in html
    )
    assert not re.search(r"(src=|href=|url\(|@import|https?:)", html)
    marks = [
        "Verdict: not extractable",
        "VAT details required by law",
        "What is missing or unclear",
        "All findings",
        "Official EN 16931 rules",
        "BR-CO-16",
        "Warnings",
        "Sources of law",
    ]
    assert [html.index(m) for m in marks] == sorted(html.index(m) for m in marks)
    for text in ("not tax advice", "do not decide the verdict", "added by tool"):
        assert text in " ".join(html.split())


@pytest.mark.parametrize("data", [
    UNB + INVOIC, UNB + INVOIC.replace(b"UNT+3+1'", b"") + UNZ,
    UNB + INVOIC.replace(b"UNT+3", b"UNT+4") + UNZ,
    UNB + INVOIC + b"UNZ+2+1'"])
def test_a_damaged_envelope_needs_a_person(stub, data):
    r = one(data)
    assert r.verdict is Verdict.NEEDS_PERSON and [c.key for c in r.checks[19:]] == ["file_complete"]


def test_a_detail_named_in_a_text_is_free_text_only_and_shows_the_text(stub):
    stub(invoice({"BG-13/BT-72": None, "BG-1[1]/BT-22": "Lieferdatum 12.01.2028"}))
    found = one().invoice.at("BG-13/BT-72")
    assert found.status is Status.FREE_TEXT_ONLY and found.target is None and found.sources


def test_html_names_terms_and_heads_other_messages(stub):
    stub(invoice({"BG-4/BT-27": None}))
    html = html_report(pipeline.check_file(UNB + INVOIC + ORDERS + b"UNZ+2+1'"))
    assert "ORDERS message, not an invoice" in html and "BG-4/BT-27" not in html
    assert "Seller name (BT-27)" in html


def test_cli(stub, tmp_path, capsys):
    stub(invoice({"BT-1": "R\n1\x1b[31m"}))
    (tmp_path / "x").mkdir()
    good = [tmp_path / "a.edi", tmp_path / "x" / "a.edi"]
    for path in good:
        path.write_bytes(UNB + INVOIC + UNZ)
    (tmp_path / "bad.edi").write_bytes(b"hello")
    (tmp_path / "orders.edi").write_bytes(UNB + ORDERS + UNZ)
    out = ["--out", str(tmp_path / "out")]
    good = [str(p) for p in good]
    assert cli.main([*good, *out]) == 0
    assert {p.name for p in (tmp_path / "out").iterdir()} == {
        f"a{n}.{e}" for n in ("", "-2") for e in ("json", "html", "csv")}
    stdout = capsys.readouterr().out
    assert len(stdout.splitlines()) == 2 and "\x1b" not in stdout and ": extractable" in stdout
    assert cli.main([str(tmp_path / "bad.edi"), str(tmp_path / "none"), *good, *out]) == 2
    captured = capsys.readouterr()
    assert captured.err.count("could not be read") == 2 and len(captured.out.splitlines()) == 2
    assert cli.main([str(tmp_path / "orders.edi"), *out]) == 2
    assert "not checked" in capsys.readouterr().out


def test_report_names_never_collide():
    names = cli._report_names([Path(p) for p in ("p/a.edi", "q/A.txt", "a-2.edi", "r/a")])
    assert len({n.lower() for n in names}) == 4
