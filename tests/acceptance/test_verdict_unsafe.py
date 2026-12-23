"""Files that must not pass as "extractable", and harmless ones that must not fail (review of M0-4).

All files are made from examples/d01b_good.edi. Expected verdicts: the verdict rules, docs/LEGAL.md, rulings
47 to 58. Where a text is only loosely related, both needs_person and not_extractable are accepted.
"""

import re

import pytest
from tests.acceptance.test_m0_d01b import (
    BUYER,
    NE,
    NP,
    OK,
    check,
    checks_by_key,
    edit,
    good,
    outputs,
    run_cli,
)

from invoic_check.model import Status
from invoic_check.paths import vendor_dir

NOTE = "FTX+AAI+++Die Ware bleibt bis zur vollständigen Bezahlung unser Eigentum.'\n"
BUYER_ID = "RFF+VA:DE000056787'\n"
ALLOWANCE = ("ALC+A+Treuerabatt gemäß Jahresvertrag:64'\nPCD+1:5'\nMOA+204:49.98'\nMOA+25:999.60'\n"
             "TAX+7+VAT+++:::19+S'\n")


def recount(text: str) -> bytes:
    count = len(re.findall(r"(?m)^(?!UNA|UNB|UNZ)[A-Z]{3}\+", text))
    return re.sub(r"UNT\+\d+\+", f"UNT+{count}+", text).encode("latin-1")


def swap(text: str, *changes: tuple[str, str]) -> str:
    for old, new in changes:
        assert old in text, old
        text = text.replace(old, new)
    return text


def ftx(text: str, code: str = "AAI") -> str:
    released = re.sub(r"([+:?])", r"?\1", text)
    return f"FTX+{code}+++{released}'\n"


def exempt(*notes: str, buyer_id: bool = True, category: str = "E", buyer: str = BUYER) -> bytes:
    """The whole invoice at 0 %: one rate, no tax, 1314.62 net and gross."""
    text = swap(
        good().decode("latin-1"),
        (NOTE, NOTE + "".join(notes)),
        ("TAX+7+VAT+++:::19+S'\nMOA+125:949.62'\nMOA+124:180.43'\n", ""),
        ("MOA+125:365.00'\nMOA+124:25.55'", "MOA+125:1314.62'\nMOA+124:0.00'"),
        (":::19+S", f":::0+{category}"),
        (":::7+S", f":::0+{category}"),
        ("MOA+176:205.98", "MOA+176:0.00"),
        ("MOA+77:1520.60", "MOA+77:1314.62"),
        ("MOA+9:1520.60", "MOA+9:1314.62"),
        (BUYER, buyer),
    )
    return recount(text if buyer_id else swap(text, (BUYER_ID, "")))


def partly_exempt(*notes: str, main: str | None = None) -> bytes:
    """D.14B: line 3 is exempt (E). Lines 1 and 2 have 19 %, or 0 % with the category `main`."""
    text = swap(
        good().decode("latin-1"),
        ("INVOIC:D:01B:UN", "INVOIC:D:14B:UN"),
        (NOTE, NOTE + "".join(notes)),
        (":::7+S", ":::0+E"),
        ("MOA+124:25.55", "MOA+124:0.00"),
        ("MOA+125:1314.62", "MOA+389:1314.62"),
        ("MOA+176:205.98", "MOA+176:180.43"),
        ("MOA+77:1520.60", "MOA+388:1495.05"),
        ("MOA+9:1520.60", "MOA+9:1495.05"),
    )
    if main:
        text = swap(text, (":::19+S", f":::0+{main}"), ("MOA+124:180.43", "MOA+124:0.00"),
                    ("MOA+176:180.43", "MOA+176:0.00"), ("1495.05", "1314.62"))
    return recount(text)


REVERSE = "Steuerschuldnerschaft des Leistungsempfängers"


# --- ruling 49: words never switch a check off
def test_reverse_charge_note_does_not_cover_an_exempt_part():
    result = check(partly_exempt(ftx(REVERSE), main="AE"))
    assert checks_by_key(result)["exemption_note"].result is NE and result.verdict is NE


def test_note_about_other_work_does_not_cover_an_exempt_part():
    text = "Hinweis: Bauleistungen nach § 13b UStG werden gesondert abgerechnet"
    assert check(partly_exempt(ftx(text))).verdict is not OK


@pytest.mark.parametrize("text", [
    "Kein Reverse Charge, kein Fall des § 13b UStG",
    "Reverse-Charge nicht anwendbar",
    "Lieferung ist nicht steuerfrei",
    "Die Lieferung ist nicht umsatzsteuerfrei",
    "Lieferung versandkostenbefreit",
    "Es gilt die Sonderregelung zu Feiertagen",
    "Zahlbar in 4 Wochen, Rechnung nach 14 UStG",
    "This supply is not exempt from VAT",
])
def test_a_text_that_gives_no_exemption_does_not_pass(text):
    assert check(exempt(ftx(text))).verdict is not OK


@pytest.mark.parametrize("text", [
    "Steuerfrei nach § 4 Nr. 12 UStG",
    "Umsatzsteuerfrei gemäß § 4 Nr. 21 UStG",
    "Gemäß § 19 UStG wird keine Umsatzsteuer berechnet",
    REVERSE,
])
def test_a_clear_statement_passes(text):
    """One exempt rate, a clear German statement: the way D.01B can say it."""
    assert check(exempt(ftx(text))).verdict is OK


def test_exempt_without_any_note_fails():
    assert check(exempt()).verdict is NE


@pytest.mark.parametrize("text", ["USt-frei", "Tax free supply", "VAT to be accounted for by the recipient",
                                  "Übergang der Steuerschuld", "not subject to VAT", "zero-rated"])
def test_other_wordings_go_to_a_person(text):
    """Not in the list of clear statements, but they may well be the note."""
    assert check(exempt(ftx(text))).verdict is NP


# --- intra-Community and triangular supplies without the buyer's VAT ID
@pytest.mark.parametrize("text", [
    "Steuerfreie innergemeinschaftliche Lieferung",
    "Steuerfreie innergem. Lieferung",
    "ig. Lieferung gem. § 4 Nr. 1b UStG",
    "innergemeinschaftl. Lieferung",
    "Innergemeinschaftliche, steuerfreie Lieferung",
    "Steuerfreie EU-Lieferung",
    "Tax free intra-EU supply, Article 138 Directive 2006/112/EC",
    "EC triangulation, Art. 141",
    "Innergemeinschaftliches Dreieckgeschäft",
])
def test_intra_eu_wording_needs_the_buyers_vat_id(text):
    assert check(exempt(ftx(text, "AGM"), buyer_id=False)).verdict is not OK


def test_exempt_supply_to_another_eu_state_needs_a_look():
    """Ruling 52: no word about it, but the buyer is in France and has no VAT ID."""
    note = ftx("Steuerfrei nach § 4 UStG")
    french = BUYER.replace("+DE'", "+FR'")
    assert check(exempt(note, buyer_id=False, buyer=french)).verdict is not OK
    assert check(exempt(note, buyer_id=False)).verdict is OK


# --- discount terms, self-billing, details that stand only in a text
def test_coded_discount_terms_are_not_overlooked():
    data = edit((ALLOWANCE, ""), ("PAT+3'\n", "PAT+22++5:3:D:10'\nPCD+12:2'\nPAT+3'\n"),
                ("MOA+260:49.98'\n", ""), ("MOA+125:1314.62", "MOA+125:1364.60"),
                ("MOA+125:949.62", "MOA+125:999.60"), ("MOA+124:180.43", "MOA+124:189.92"),
                ("MOA+176:205.98", "MOA+176:215.47"), ("MOA+77:1520.60", "MOA+77:1580.07"),
                ("MOA+9:1520.60", "MOA+9:1580.07"))
    result = check(data)
    row = checks_by_key(result)["agreed_reductions"]
    assert row.applies and row.result is NP and result.verdict is NP


@pytest.mark.parametrize("word", ["Gutschrift", "Gutschriftsanzeige", "Abrechnungsgutschrift",
                                  "Selbstfakturierung", "Self-billed invoice", "Selfbilling"])
def test_self_billing_words_go_to_a_person(word):
    result = check(edit((NOTE, NOTE + ftx(word))))
    assert checks_by_key(result)["self_billing"].result is NP and result.verdict is NP


@pytest.mark.parametrize("change, text, key", [
    ("DTM+35:20280112:102'\n", "Leistungsdatum entspricht Rechnungsdatum", "supply_date"),
    ("DTM+35:20280112:102'\n", "Lieferdatum: 12.01.2028", "supply_date"),
    ("RFF+VA:DE000012342'\n", "USt-IdNr. DE000012342, St.-Nr. 12/345/67890", "seller_tax_id"),
])
def test_a_detail_only_in_free_text_goes_to_a_person(change, text, key):
    result = check(edit((change, ""), (NOTE, NOTE + ftx(text))))
    assert checks_by_key(result)[key].result is NP and result.verdict is NP


# --- file cannot be written or is damaged
@pytest.mark.parametrize("old, new", [
    ("RE-2028-00417+9", "RE-2028\x0b00417+9"), ("RE-2028-00417+9", "RE-2028\x0000417+9"),
    ("NAD+SE+2099999000014::9++Muster", "NAD+SE+2099999000014::9++\x07Muster"),
])
def test_control_characters_never_pass(old, new):
    result = check(edit((old, new)))
    assert result.verdict is NP


def test_an_invoice_that_cannot_be_written_never_passes(monkeypatch):
    from invoic_check import pipeline, ubl

    def fail(_):
        raise ubl.UblError("BT-1: for this test")

    assert hasattr(pipeline, "to_ubl")
    monkeypatch.setattr(pipeline, "to_ubl", fail)
    assert check(good()).verdict is NP


@pytest.mark.parametrize("old, new", [
    ("UNT+63+1'\nUNZ+1+REF0000417'", ""), ("UNZ+1+REF0000417'", ""), ("UNT+63+1", "UNT+60+1"),
    ("UNZ+1+", "UNZ+3+"),
])
def test_a_damaged_envelope_never_passes(old, new):
    text = good().decode("latin-1")
    assert text.count(old) == 1
    assert check(text.replace(old, new).encode("latin-1")).verdict is NP


@pytest.mark.parametrize("stated, verdict", [(1, OK), (2, OK), (3, NP), (0, NP)])
def test_unz_may_count_an_attachment_or_not(stated, verdict):
    """Ruling 71: one message and one object. The official samples 2 and 5 count only the message."""
    data = good().replace(b"UNZ+1+", b"UNO+P1+1:D1+13:text/plain+3'abcUNP+3+P1'\nUNZ+%d+" % stated)
    assert check(data).verdict is verdict


@pytest.mark.parametrize("n", [2, 5])
def test_official_samples_with_an_object_are_complete(n):
    path = vendor_dir() / f"en16931/edifact/examples/EDIFACT_EXAMPLE{n}.TXT"
    assert "file_complete" not in checks_by_key(check(path))


# --- rulings 54 to 56
@pytest.mark.parametrize("new", ["ALC+A'", "ALC+A++++DI'"])
def test_an_allowance_without_a_reason_passes(new):
    assert check(edit(("ALC+A+Treuerabatt gemäß Jahresvertrag:64'", new))).verdict is OK


def test_a_delivery_date_on_every_line_passes():
    text = swap(good().decode("latin-1"), ("DTM+35:20280112:102'\n", ""))
    text = re.sub(r"(QTY\+47:[^']*'\n)", r"\1DTM+35:20280112:102'\n", text)
    result = check(recount(text))
    assert result.verdict is OK
    for n in (1, 2, 3):
        for term in ("BT-134", "BT-135"):
            f = result.invoice.at(f"BG-25[{n}]/BG-26/{term}")
            assert (f.target, f.status) == ("2028-01-12", Status.DIFFERENT_FORM)


def test_a_delivery_date_on_some_lines_only_fails():
    text = swap(good().decode("latin-1"), ("DTM+35:20280112:102'\n", ""),
                ("QTY+47:4:H87'\n", "QTY+47:4:H87'\nDTM+35:20280112:102'\n"))
    assert check(recount(text)).verdict is NE


def test_total_tax_against_the_tax_per_rate_is_a_contradiction():
    result = check(edit(("MOA+176:205.98", "MOA+176:215.98"), ("MOA+77:1520.60", "MOA+77:1530.60"),
                        ("MOA+9:1520.60", "MOA+9:1530.60")))
    assert checks_by_key(result)["rate_and_tax"].result is NE and result.verdict is NE


# --- the CSV travels alone (ruling 57)
def test_csv_opens_in_german_excel_and_states_verdict_and_disclaimer(tmp_path):
    source = tmp_path / "a.edi"
    source.write_bytes(good())
    assert run_cli(source, "--out", tmp_path / "out").returncode == 0
    raw = (tmp_path / "out" / "a.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b";" in raw.splitlines()[0]
    js, _, rows = outputs(tmp_path, good(), "b")
    assert rows
    for row in rows:
        assert row["verdict"] == "extractable" and "not tax advice" in row["notice"]


@pytest.mark.parametrize("value", ["Muster;=HYPERLINK(1)", " =1+1 GmbH", "Muster;@SUM(1)", "Muster; =1+1"])
def test_csv_formulas_after_a_separator_are_neutralised(tmp_path, value):
    released = re.sub(r"([+:?'])", r"?\1", value)
    _, _, rows = outputs(tmp_path, edit(("Beispielhaus Söhne & Co. KG", released)))
    assert any(part in (cell or "") for row in rows for cell in row.values()
               for part in ("HYPERLINK", "1+1", "@SUM"))
    for row in rows:
        for cell in row.values():
            assert not re.search(r"(^|;)\s*[=@]", cell or ""), cell


def test_reasons_say_what_was_looked_for():
    """A sentence such as 'the file contains no discount terms' claims more than a search can show."""
    for c in check(good()).checks:
        assert not re.search(r"^No text about|contains no|no text says", c.reason), c
