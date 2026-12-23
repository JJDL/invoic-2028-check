import time

import pytest

from invoic_check.wording import (
    EXEMPT,
    EXPORT,
    INTRA_EU,
    LIMIT,
    REVERSE,
    names_supply_date,
    names_tax_number,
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


def test_the_customers_number_is_not_the_sellers():
    text = "Ihre USt-IdNr. DE000056787"
    assert names_tax_number(text, buyer=True) and not names_tax_number(text)


@pytest.mark.parametrize("piece", ["a", "steuer", "nicht ", "§", "§ 4 nr 1 ", "1 ",
                                   "liefer", "ust id ", "kunde "])
def test_long_texts_take_no_long_time(piece):
    text, start = piece * (60_000 // len(piece)), time.process_time()
    read(text), names_supply_date(text), names_tax_number(text), names_tax_number(text, buyer=True)
    assert time.process_time() - start < 3
