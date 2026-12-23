"""Follow-ups of the second review of M0-4 (rulings 81 to 85): loose ends that could pass a doubtful file, and
ordinary German invoices that must not end up with a person."""

import pytest
from tests.acceptance.test_m0_d01b import BUYER, LINE3, NE, NP, OK, check, checks_by_key, edit, good
from tests.acceptance.test_verdict_unsafe import NOTE, exempt, ftx

from invoic_check.model import Status


# --- ruling 81: a coded reason must say something
@pytest.mark.parametrize("text", ["-", ".", "n/a", "xxx", "0", "???", "zzgl. 19 % MwSt", "plus 7 % VAT",
                                  "Steuerbefreiung abgelehnt", "evtl. steuerfrei"])
def test_a_coded_reason_without_a_reason_goes_to_a_person(text):
    assert check(exempt(ftx(text, "AGM"))).verdict is NP


@pytest.mark.parametrize("text", ["Vermietung von Wohnraum", "Steuerfrei nach § 4 Nr. 12 UStG",
                                  "Heilbehandlung"])
def test_a_coded_reason_in_own_words_still_passes(text):
    assert check(exempt(ftx(text, "AGM"))).verdict is OK


# --- ruling 82: notes are read together
@pytest.mark.parametrize("notes", [
    ("Bitte beachten: es handelt sich nicht um eine", "steuerfreie Leistung gem. § 4 Nr. 11 UStG"),
    ("Steuerfrei nach § 4 Nr. 12 UStG", "Obiger Hinweis ist gegenstandslos"),
    ("Kein Fall von", "Steuerschuldnerschaft des Leistungsempfängers"),
])
def test_a_note_taken_back_by_another_goes_to_a_person(notes):
    assert check(exempt(*map(ftx, notes))).verdict is NP


def test_an_ordinary_note_beside_a_clear_one_does_no_harm():
    notes = ("Steuerfrei nach § 4 Nr. 12 UStG", "Wir danken für Ihren Auftrag",
             "Es gelten unsere Allgemeinen Geschäftsbedingungen")
    assert check(exempt(*map(ftx, notes))).verdict is OK


# --- ruling 83: envelope and country codes
def test_an_attachment_shorter_than_announced_goes_to_a_person():
    data = good().replace(b"UNZ+1+", b"UNO+P1+1:D1+13:text/plain+50'abcdefghijUNP+50+P1'\nUNZ+2+")
    assert check(data).verdict is NP


@pytest.mark.parametrize("country", ["F", "FRA", "Frankreich", "XX", "250"])
def test_a_country_that_is_no_iso_code_goes_to_a_person(country):
    result = check(edit((BUYER, BUYER.replace("+DE'", f"+{country}'"))))
    assert result.invoice.at("BG-7/BG-8/BT-55").status is Status.AMBIGUOUS and result.verdict is NP


# --- ruling 84: a text softens a missing detail only if it can hold it
def test_the_buyers_tax_number_does_not_stand_in_for_the_sellers():
    data = edit(("RFF+VA:DE000012342'\n", ""), (NOTE, NOTE + ftx("Steuernummer des Kunden: 12/345/67890")))
    assert checks_by_key(check(data))["seller_tax_id"].result is NE


def test_an_unknown_delivery_date_is_missing():
    data = edit(("DTM+35:20280112:102'\n", ""), (NOTE, NOTE + ftx("Liefertermin unbekannt, Abrechnung 2028")))
    assert checks_by_key(check(data))["supply_date"].result is NE


def test_a_text_is_not_shown_as_the_source_of_a_detail_it_lacks():
    inv = check(exempt(ftx("Steuerfreie ig. Lieferung"), buyer_id=False)).invoice
    found = inv.at("BG-7/BT-48")
    assert found is None or found.status is Status.MISSING


# --- ruling 85: ordinary invoices
@pytest.mark.parametrize("text", [
    "Gutschrift erfolgt bei Rücksendung der Mehrwegpaletten",
    "Die Lieferung erfolgt aus unserem EU-Zentrallager",
    "Your account for payments: 4711",
])
def test_ordinary_notes_do_not_need_a_person(text):
    assert check(edit((NOTE, NOTE + ftx(text)))).verdict is OK


def test_the_word_gutschrift_in_an_item_name_is_no_self_billing():
    line = LINE3.replace("Fachbuch Büroorganisation, 3. Auflage", "Gutschrift Leergut")
    assert line != LINE3
    assert check(edit((LINE3, line))).verdict is OK


def test_the_word_gutschrift_on_a_credit_note_is_no_self_billing():
    data = edit(("BGM+380+", "BGM+381+"), (NOTE, NOTE + ftx("Gutschrift zu Rechnung RE-2028-00311")))
    assert checks_by_key(check(data))["self_billing"].result is OK


def test_the_full_sentence_on_reverse_charge_is_clear():
    text = "Die Steuerschuldnerschaft geht gemäß § 13b UStG auf den Leistungsempfänger über"
    assert check(exempt(ftx(text))).verdict is OK


# --- ruling 86: which statement makes the buyer's VAT ID a must
def test_a_clear_intra_community_note_without_the_buyers_id_is_not_extractable():
    text = "Steuerfreie innergemeinschaftliche Lieferung"
    assert check(exempt(ftx(text), buyer_id=False)).verdict is NE
