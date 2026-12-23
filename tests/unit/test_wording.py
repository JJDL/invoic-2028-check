import time

import pytest

from invoic_check.wording import (
    EXEMPT,
    EXPORT,
    INTRA_EU,
    LIMIT,
    REVERSE,
    disturbs,
    gives_reason,
    named_details,
    names_self_billing,
    read,
    read_code,
)

CLEAR = [
    ("Steuerfrei nach § 4 Nr. 12 Buchst. a UStG", EXEMPT),
    ("UMSATZSTEUERFREI GEM. PAR. 4 NR. 21 USTG", EXEMPT),
    ("Steuerschuldnerschaft des Leistungsempf\u00e4ngers (§ 13b UStG)", REVERSE),
    ("Reverse charge", REVERSE),
    ("Steuerfreie innergemeinschaftliche Lieferung nach § 4 Nr. 1b i.V.m. § 6a UStG", INTRA_EU),
    ("Steuerfreie Ausfuhrlieferung", EXPORT),
]


@pytest.mark.parametrize("text,topic", CLEAR)
def test_a_clear_statement(text, topic):
    assert read(text).clear == {topic}


@pytest.mark.parametrize("text,topic", CLEAR)
@pytest.mark.parametrize("frame", [
    "Kein Fall: {}", "{} trifft nicht zu", "{} nur f\u00fcr Position 2", "Falls {}, bitte melden", "{}?",
    "Verpackung: {}", "{}, siehe Anlage", "{} (altes Projekt 7)", "Non-{}"])
def test_one_more_word_makes_it_a_hint(frame, text, topic):
    said = read(frame.format(text))
    assert not said.clear and topic in said.loose


@pytest.mark.parametrize("text", ["Vielen Dank", "Lieferung frei Haus", "Zahlbar in 4 Wochen",
                                  "Halle 13b", ""])
def test_other_texts_say_nothing(text):
    said = read(text)
    assert not said.clear and not said.loose


def test_paragraph_must_fit_the_statement():
    for text in ("Steuerfrei nach § 14 UStG", "Steuerfrei nach § 13b UStG", "Steuerfrei nach § 4 VOB",
                 "§ 4 UStG §"):
        assert not read(text).clear


def test_a_restriction_is_noticed():
    assert LIMIT in read("Gilt nicht f\u00fcr Position 3").loose


def test_codes():
    assert read_code("VATEX-EU-AE").clear == {REVERSE} and read_code("VATEX-EU-132").clear == {EXEMPT}
    assert not read_code("other").clear


@pytest.mark.parametrize("text,terms", [
    ("Leistungszeitraum: Januar 2028", {"BT-72"}), ("Rechnungsdatum entspricht Lieferdatum", {"BT-72"}),
    ("Ware am 12.01.2028 geliefert", {"BT-72"}), ("Lieferung KW 3", {"BT-72"}),
    ("Liefertermin unbekannt, bestellt am 03.01.2028", set()), ("Lieferdatum siehe Lieferschein", set()),
    ("USt-IdNr. DE000012342, St.-Nr. 12/345/67890", {"BT-31", "BT-32"}),
    ("Ihre USt-IdNr. DE000056787, unsere USt-IdNr. DE000012342", {"BT-31", "BT-48"}),
    ("Steuernummer des Kunden: 12/345/67890", set()), ("Steuernummer folgt", set()),
    ("IBAN DE13 0000 0000 0000 0123 45", set()), ("Steuersatz 19", set()),
    ("Rechnungsnummer: RE-7", {"BT-1"}), ("Rechnungsnummer folgt", set()),
    ("Lieferdatum: 12. Januar 2028. Zahlbar sofort.", {"BT-72"}),
    ("Lieferdatum 12.01.2028, zahlbar bis 16.02.2028", {"BT-72"}),
    ("Zahlbar 10 Tage nach Lieferung am 16.02.2028", set()), ("Lieferung bis 16.02.2028", set()),
    ("Rechnungsdatum: 17.01.2028", {"BT-2"}), ("Rechnungsdatum folgt", set()),
])
def test_details_that_a_text_holds(text, terms):
    assert named_details(text) == terms


@pytest.mark.parametrize("text,invoice,credit_note", [
    ("Gutschriftsanzeige", True, False), ("Abrechnung per Gutschrift", True, True), ("Self-billing", True,
    True),
    ("Bei Rückgabe erhalten Sie eine Gutschrift", False, False), ("Gutschrift folgt separat", False, False),
    ("Gutschrift folgt. Abrechnung im Gutschriftverfahren", True, True), ("Vielen Dank", False, False),
    ("Gutschrift für Ihre Lieferung von 20 Paletten", True, False), ("Gutschrift Nr. 7", True, False),
    ("Zahlung gilt mit Gutschrift auf unserem Konto als erfolgt", True, False),
    ("Pfandgutschrift", False, False),
    ("Erstellt durch den Leistungsempfänger", True, True), ("Abrechnung über Ihre Milch", True, True),
    ("Rechnung im Namen und für Rechnung des Lieferanten", True, True), ("Credit note 7", True, False),
    ("A credit note will be issued upon return of the goods", False, False),
])
def test_the_word_gutschrift(text, invoice, credit_note):
    assert names_self_billing(text, False) is invoice and names_self_billing(text, True) is credit_note


@pytest.mark.parametrize("text", ["-", "abc", "0", "xxx", "Hinweis", "7 % MwSt", "zzgl. Steuer",
                                  "eventuell befreit", "Ware", "Laut Vereinbarung",
                                  "Lieferung nach § 4 AGB",
                                  "Vermietung?", "steuerpflichtig"])
def test_a_reason_that_is_none(text):
    assert not gives_reason(text) and gives_reason("Vermietung")


@pytest.mark.parametrize("text,expected", [
    ("Kein Fall von", True), ("nur Position 3", True), ("Hinweis ist ungültig", True), ("Vielen Dank", False),
    ("Kein Skonto", False), ("Lieferung No. 5", False), ("Reklamationen nicht nach 8 Tagen", False),
    ("Obiger Vermerk stimmt nicht, Zahlung wie bisher", True),
    ("Obiger Vermerk gilt nicht für Zahlungen", True),
    ("Es wird Umsatzsteuer berechnet", True), ("Zuzüglich 19 %", True), ("2 % Skonto", False),
    ("USt-IdNr. DE000012342", False), ("Steuerberater Müller", False)])
def test_notes_that_change_another_note(text, expected):
    assert disturbs(text) is expected


@pytest.mark.parametrize("piece", ["a", "steuer", "nicht ", "§", "§ 4 nr 1 ", "1 ",
                                   "liefer", "ust id ", "kunde ", "b", "folgt ", "12 ", "2028 "])
def test_long_texts_take_no_long_time(piece):
    text, start = piece * (60_000 // len(piece)), time.process_time()
    read(text), named_details(text), gives_reason(text), disturbs(text), names_self_billing(text, False)
    assert time.process_time() - start < 3
