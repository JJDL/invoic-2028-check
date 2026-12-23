"""The reverse reader itself: reads all official examples, loses nothing, puts values where they belong."""

from pathlib import Path

import pytest
from lxml import etree
from tests.support.ubl_reader import CAC, CBC, UnknownContent, read_ubl

from invoic_check.paths import vendor_dir

EXAMPLES = vendor_dir() / "en16931/ubl/examples"
FILES = sorted(p for p in EXAMPLES.iterdir() if p.suffix.lower() == ".xml")
XRECHNUNG = sorted(
    p
    for p in (vendor_dir() / "xrechnung-testsuite/src/test").rglob("*_ubl.xml")
    if "extension" not in p.parts
)


def test_file_lists_are_complete():
    """Catches an empty glob that would make the tests below pass without reading anything."""
    assert len(FILES) == 19
    assert len(XRECHNUNG) > 30


@pytest.mark.parametrize("path", FILES + XRECHNUNG, ids=lambda p: p.name)
def test_reads_official_file_without_unknown_content(path: Path):
    """Catches a term the reader does not know (it raises on anything unread)."""
    terms = read_ubl(path)
    assert {"BT-1", "BT-2", "BG-4/BT-27", "BG-7/BT-44", "BG-22/BT-115", "BG-25[1]/BT-131"} <= terms.keys()


@pytest.mark.parametrize(
    "name", ["ubl-tc434-example2.xml", "ubl-tc434-example5.xml", "ubl-tc434-creditnote1.xml"]
)
def test_every_text_and_attribute_counts(name):
    """Catches silent loss: change any single text or attribute, and the result must change or be refused."""
    root = etree.fromstring((EXAMPLES / name).read_bytes())
    before = read_ubl(etree.tostring(root))
    unnoticed = []

    def result():
        try:
            return read_ubl(etree.tostring(root))
        except UnknownContent:
            return None

    for el in [e for e in root.iter() if isinstance(e.tag, str)]:
        if len(el) == 0:
            old, el.text = el.text, (el.text or "") + "9"
            if result() == before:
                unnoticed.append(el.tag)
            el.text = old
        for attr in [a for a in el.attrib if "schemaLocation" not in a]:
            old = el.get(attr)
            el.set(attr, old + "9")
            if result() == before:
                unnoticed.append((el.tag, attr))
            el.set(attr, old)
    # Only the name of the seller's non-VAT scheme (LOC in example 5) is not returned: all but VAT is BT-32.
    allowed = [f"{{{CBC}}}ID"] if name.endswith("example5.xml") else []
    assert unnoticed == allowed
    assert result() == before


@pytest.mark.parametrize(
    "parent, tag",
    [
        (".", f"{{{CBC}}}UUID"),
        (f".//{{{CAC}}}Item", f"{{{CBC}}}PackSizeNumeric"),
        (f".//{{{CAC}}}Party", f"{{{CBC}}}WebsiteURI"),
        (".", f"{{{CBC}}}DueDate"),
        (".", "{urn:foreign}Extra"),
    ],
)
def test_unknown_or_repeated_element_is_refused(parent, tag):
    """Catches a reader that skips elements it does not know, or takes only the first of two."""
    root = etree.fromstring((EXAMPLES / "ubl-tc434-example1.xml").read_bytes())
    etree.SubElement(root.find(parent), tag).text = "2015-01-09"
    with pytest.raises(UnknownContent):
        read_ubl(etree.tostring(root))


def test_values_stand_under_the_right_term():
    """Catches swapped terms. Values copied by hand from ubl-tc434-example5.xml."""
    got = read_ubl(EXAMPLES / "ubl-tc434-example5.xml")
    expected = {
        "BT-1": "TOSL110",
        "BT-6": "EUR",
        "BT-10": "qwerty",
        "BT-11": "Project345",
        "BT-12": "2013-05",
        "BT-13": "PO4711",
        "BT-14": "123",
        "BT-15": "3544",
        "BT-16": "5433",
        "BT-17": "Lot567",
        "BT-19": "67543",
        "BG-3[1]/BT-25": "TOSL109",
        "BG-3[1]/BT-26": "2013-03-10",
        "BG-4/BT-27": "SellerCompany",
        "BG-4/BT-28": "SelCo",
        "BG-4/BT-31": "NL16356706",
        "BG-4/BT-32": "NL16356706",
        "BG-4/BT-33": "Export",
        "BG-4/BT-34": "info@selco.nl",
        "BG-4/BG-5/BT-36": "Om de hoek",
        "BG-4/BG-5/BT-37": "Grootstad",
        "BG-4/BG-5/BT-38": "54321",
        "BG-4/BG-5/BT-39": "Overijssel",
        "BG-7/BT-45": "Buyco",
        "BG-7/BG-8/BT-52": "Anytown",
        "BG-7/BG-8/BT-53": "101",
        "BG-7/BG-9/BT-56": "John Hansen",
        "BG-10/BT-59": "Dagobert Duck",
        "BG-11/BT-62": "Dick Panama",
        "BG-11/BT-63": "DK16356609",
        "BG-13/BT-70": "Logistic service Ltd",
        "BG-13/BT-72": "2013-04-15",
        "BG-13/BG-14/BT-73": "2013-03-10",
        "BG-13/BG-15/BT-77": "Deliverycity",
        "BG-16/BG-19/BT-89": "123456",
        "BG-16/BG-19/BT-91": "DK1212341234123412",
        "BG-20[1]/BT-92": "150.00",
        "BG-20[1]/BT-93": "1500.00",
        "BG-20[1]/BT-94": "10",
        "BG-20[1]/BT-98": "100",
        "BG-21[1]/BT-104": "Packaging",
        "BG-21[1]/BT-105": "ABL",
        "BG-22/BT-107": "150.00",
        "BG-22/BT-110": "675.00",
        "BG-22/BT-111": "628.62",
        "BG-22/BT-113": "2337.50",
        "BG-23[2]/BT-116": "2500.00",
        "BG-23[2]/BT-117": "300.00",
        "BG-23[2]/BT-119": "12",
        "BG-25[1]/BT-128": "Object2",
        "BG-25[1]/BT-133": "ACC7654",
        "BG-25[1]/BG-26/BT-135": "2013-04-10",
        "BG-25[1]/BG-27[1]/BT-136": "100.00",
        "BG-25[1]/BG-28[1]/BT-144": "Packaging",
        "BG-25[1]/BG-29/BT-146": "1.00",
        "BG-25[1]/BG-29/BT-147": "0.10",
        "BG-25[1]/BG-29/BT-148": "1.10",
        "BG-25[1]/BG-31/BT-153": "Printing paper",
        "BG-25[1]/BG-31/BT-155": "JB007",
        "BG-25[1]/BG-31/BT-156": "BUY123",
        "BG-25[1]/BG-31/BT-159": "NL",
        "BG-25[1]/BG-31/BG-32[1]/BT-161": "2 mm",
    }
    assert {p: got[p][0] for p in expected if p in got} == expected
    assert got["BG-4/BT-29[1]"] == ("5790000436101", {"scheme": "0088"})
    assert got["BG-25[1]/BG-31/BT-158[1]"] == ("12344321", {"scheme": "ZZZ"})
    assert got["BG-24[2]/BT-125"][1] == {"mime": "application/pdf", "filename": "EHF.pdf"}


def test_credit_note_and_note_code():
    """Catches a reader that only knows invoices, or that leaves the BT-21 code inside the text."""
    credit = read_ubl(EXAMPLES / "ubl-tc434-creditnote1.xml")
    assert credit["BT-3"][0] == "381" and "BG-25[1]/BT-129" in credit
    raw = (EXAMPLES / "ubl-tc434-example4.xml").read_bytes()
    coded = read_ubl(raw.replace(b"<cbc:Note>", b"<cbc:Note>#GEN#"))
    assert coded["BG-1[1]/BT-21"][0] == "GEN"
    assert coded["BG-1[1]/BT-22"][0] == "Ordered through our website"
