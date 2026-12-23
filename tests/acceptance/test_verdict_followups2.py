"""Findings of the review of M0-6 (rulings 102 to 105)."""

import pytest
from tests.acceptance.test_m0_d01b import NE, NP, OK, check, checks_by_key, edit
from tests.acceptance.test_verdict_unsafe import NOTE, exempt, ftx

from invoic_check.model import Status


# --- ruling 102: self-billing in plain words
@pytest.mark.parametrize("text", [
    "Gutschrift über Ihre Lieferungen",
    "Wir erteilen Ihnen Gutschrift über Ihre Lieferungen im Januar",
    "Gutschrift für Ihre Leistungen im Januar 2028",
    "Gutschrift für gelieferte Milch Januar 2028",
    "Gutschrift über Honorar",
    "Gutschrift nach § 14 Abs. 2 UStG",
    "Sie erhalten folgende Gutschrift",
    "Diese Gutschrift wird vom Leistungsempfänger ausgestellt",
    "Gutschrift Milchgeld, Betrag wird auf Ihr Konto überwiesen",
])
def test_a_plain_self_billing_note_goes_to_a_person(text):
    result = check(edit((NOTE, NOTE + ftx(text))))
    assert checks_by_key(result)["self_billing"].result is NP and result.verdict is NP


@pytest.mark.parametrize("text", [
    "Gutschrift erfolgt bei Rücksendung der Mehrwegpaletten",
    "Gutschrift für Ihre Retoure folgt",
    "Pfand: Gutschrift nach Rückgabe des Leerguts",
])
def test_a_return_or_future_credit_is_harmless(text):
    assert check(edit((NOTE, NOTE + ftx(text)))).verdict is OK


def test_gutschrift_as_document_name_goes_to_a_person():
    assert check(edit(("BGM+380+", "BGM+380:::Gutschrift+"))).verdict is NP


# --- ruling 103: notes that take back or contradict the exemption
@pytest.mark.parametrize("second", [
    "Obiger Hinweis ist nicht zutreffend, Kontoauszug folgt",
    "Bitte Steuerhinweis nicht beachten, Zahlung wie üblich",
    "Die Leistung ist umsatzsteuerpflichtig",
    "Steuerpflichtiger Umsatz",
    "Die Umsatzsteuer von 19 % wird nachberechnet",
])
def test_a_second_note_against_the_exemption_goes_to_a_person(second):
    assert check(exempt(ftx("Steuerfrei nach § 4 Nr. 11 UStG"), ftx(second))).verdict is NP


@pytest.mark.parametrize("second", ["Kein Skonto", "Angaben ohne Gewähr", "Zahlung sofort, kein Abzug"])
def test_everyday_negations_stay_harmless(second):
    assert check(exempt(ftx("Steuerfrei nach § 4 Nr. 11 UStG"), ftx(second))).verdict is OK


# --- ruling 104
@pytest.mark.parametrize("point", ["DTM+432'\n", "DTM+432:20280216:102'\n"])
def test_tax_due_on_payment_counts_with_and_without_a_date(point):
    assert check(edit(("DTM+35:", point + "DTM+35:"))).verdict is NP


def test_an_unknown_currency_code_goes_to_a_person():
    result = check(edit(("CUX+2:EUR:4", "CUX+2:XXQ:4")))
    assert result.invoice.at("BT-5").status is Status.AMBIGUOUS and result.verdict is NP


# --- ruling 105
def test_a_payment_date_is_no_supply_date():
    data = edit(("DTM+35:20280112:102'\n", ""),
                (NOTE, NOTE + ftx("Lieferung nach Zahlungseingang bis 16.02.2028")))
    assert checks_by_key(check(data))["supply_date"].result is NE


@pytest.mark.parametrize("text", ["Ware", "Standard", "Laut Vereinbarung"])
def test_a_coded_reason_that_gives_no_reason_goes_to_a_person(text):
    assert check(exempt(ftx(text, "AGM"))).verdict is NP
