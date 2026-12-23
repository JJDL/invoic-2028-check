import re
from decimal import Decimal
from functools import cache

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree
from saxonche import PySaxonProcessor
from tests.support.ubl_reader import read_ubl

from invoic_check.model import Finding, MappedInvoice, Status
from invoic_check.paths import vendor_dir
from invoic_check.terms import TERMS, path_pattern, pattern_of
from invoic_check.ubl import CREDIT_NOTE_CODES, ORDER, PLACES, UblError, to_ubl

NS = {"cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
      "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"}
SVRL = "{http://purl.oclc.org/dsdl/svrl}"

# One finding for every path, each value used once. Amounts add up, so that the official rules can pass.
FULL: dict[str, str | tuple[str, dict[str, str]]] = {
    "BT-1": "RE-4711", "BT-2": "2028-01-31", "BT-3": "380", "BT-5": "EUR", "BT-6": "SEK",
    "BT-7": "2028-01-30",
    "BT-9": "2028-02-28", "BT-10": "BUYREF", "BT-11": "PROJECT", "BT-12": "CONTRACT", "BT-13": "ORDER",
    "BT-14": "SALESORDER", "BT-15": "RECADV", "BT-16": "DESADV", "BT-17": "LOT",
    "BT-18": ("OBJECT", {"scheme": "ABT"}),
    "BT-19": "COSTCENTRE", "BT-20": "30 days net",
    "BG-1[1]/BT-21": "AAI", "BG-1[1]/BT-22": "First note", "BG-1[2]/BT-22": "Second note",
    "BG-2/BT-23": "PROCESS", "BG-2/BT-24": "urn:cen.eu:en16931:2017",
    "BG-3[1]/BT-25": "OLD-1", "BG-3[1]/BT-26": "2027-12-01", "BG-3[2]/BT-25": "OLD-2",
    "BG-4/BT-27": "Seller GmbH", "BG-4/BT-28": "Seller Trading",
    "BG-4/BT-29[1]": ("4000001000005", {"scheme": "0088"}), "BG-4/BT-29[2]": "SUPPLIERNO",
    "BG-4/BT-30": ("HRB1", {"scheme": "0002"}), "BG-4/BT-31": "DE111111125", "BG-4/BT-32": "201/123/12340",
    "BG-4/BT-33": "Managing director A", "BG-4/BT-34": ("seller@example.com", {"scheme": "EM"}),
    "BG-4/BG-5/BT-35": "S street", "BG-4/BG-5/BT-36": "S line 2", "BG-4/BG-5/BT-37": "S city",
    "BG-4/BG-5/BT-38": "10115", "BG-4/BG-5/BT-39": "S region", "BG-4/BG-5/BT-40": "DE",
    "BG-4/BG-5/BT-162": "S line 3",
    "BG-4/BG-6/BT-41": "S contact", "BG-4/BG-6/BT-42": "+49 1", "BG-4/BG-6/BT-43": "s.contact@example.com",
    "BG-7/BT-44": "Buyer AG", "BG-7/BT-45": "Buyer Trading",
    "BG-7/BT-46": ("4000001000012", {"scheme": "0060"}),
    "BG-7/BT-47": ("HRB2", {"scheme": "0003"}), "BG-7/BT-48": "ATU12345675",
    "BG-7/BT-49": ("buyer@example.com", {"scheme": "0204"}),
    "BG-7/BG-8/BT-50": "B street", "BG-7/BG-8/BT-51": "B line 2", "BG-7/BG-8/BT-52": "B city",
    "BG-7/BG-8/BT-53": "1010", "BG-7/BG-8/BT-54": "B region", "BG-7/BG-8/BT-55": "AT",
    "BG-7/BG-8/BT-163": "B line 3",
    "BG-7/BG-9/BT-56": "B contact", "BG-7/BG-9/BT-57": "+43 1", "BG-7/BG-9/BT-58": "b.contact@example.com",
    "BG-10/BT-59": "Payee KG", "BG-10/BT-60": ("PAYEENO", {"scheme": "0007"}),
    "BG-10/BT-61": ("HRB3", {"scheme": "0009"}),
    "BG-11/BT-62": "Agent", "BG-11/BT-63": "FR12345678901",
    "BG-11/BG-12/BT-64": "T street", "BG-11/BG-12/BT-65": "T line 2", "BG-11/BG-12/BT-66": "T city",
    "BG-11/BG-12/BT-67": "75001", "BG-11/BG-12/BT-68": "T region", "BG-11/BG-12/BT-69": "FR",
    "BG-11/BG-12/BT-164": "T line 3",
    "BG-13/BT-70": "Delivery party", "BG-13/BT-71": ("4000001000029", {"scheme": "0096"}),
    "BG-13/BT-72": "2028-01-15", "BG-13/BG-14/BT-73": "2028-01-01", "BG-13/BG-14/BT-74": "2028-01-29",
    "BG-13/BG-15/BT-75": "D street", "BG-13/BG-15/BT-76": "D line 2", "BG-13/BG-15/BT-77": "D city",
    "BG-13/BG-15/BT-78": "8010", "BG-13/BG-15/BT-79": "D region", "BG-13/BG-15/BT-80": "CH",
    "BG-13/BG-15/BT-165": "D line 3",
    "BG-16/BT-81": "30", "BG-16/BT-82": "Transfer", "BG-16/BT-83": "PAYREF",
    "BG-16/BG-17[1]/BT-84": "DE02120300000000202051", "BG-16/BG-17[1]/BT-85": "Account name",
    "BG-16/BG-17[1]/BT-86": "BYLADEM1001",
    "BG-16/BG-18/BT-87": "123456", "BG-16/BG-18/BT-88": "Card holder",
    "BG-16/BG-19/BT-89": "MANDATE", "BG-16/BG-19/BT-90": "DE98ZZZ09999999999",
    "BG-16/BG-19/BT-91": "DE75512108001245126199",
    "BG-20[1]/BT-92": "10.00", "BG-20[1]/BT-93": "200.00", "BG-20[1]/BT-94": "5", "BG-20[1]/BT-95": "S",
    "BG-20[1]/BT-96": "19", "BG-20[1]/BT-97": "Rebate", "BG-20[1]/BT-98": "100",
    "BG-21[1]/BT-99": "20.00", "BG-21[1]/BT-100": "250.00", "BG-21[1]/BT-101": "8", "BG-21[1]/BT-102": "S",
    "BG-21[1]/BT-103": "19", "BG-21[1]/BT-104": "Freight", "BG-21[1]/BT-105": "FC",
    "BG-22/BT-106": "95.00", "BG-22/BT-107": "10.00", "BG-22/BT-108": "20.00", "BG-22/BT-109": "105.00",
    "BG-22/BT-110": "19.95", "BG-22/BT-111": "210.07", "BG-22/BT-112": "124.95", "BG-22/BT-113": "24.90",
    "BG-22/BT-114": "0.05", "BG-22/BT-115": "100.10",
    "BG-23[1]/BT-116": "105.00", "BG-23[1]/BT-117": "19.95", "BG-23[1]/BT-118": "S", "BG-23[1]/BT-119": "19",
    "BG-24[1]/BT-122": "ANNEX", "BG-24[1]/BT-123": "Annex text",
    "BG-24[1]/BT-124": "https://example.com/annex",
    "BG-24[1]/BT-125": ("QUJD", {"mime": "text/csv", "filename": "annex.csv"}),
    "BG-25[1]/BT-126": "10", "BG-25[1]/BT-127": "Line note",
    "BG-25[1]/BT-128": ("LINEOBJECT", {"scheme": "AAK"}),
    "BG-25[1]/BT-129": "3", "BG-25[1]/BT-130": "H87", "BG-25[1]/BT-131": "95.00",
    "BG-25[1]/BT-132": "ORDERLINE",
    "BG-25[1]/BT-133": "LINECOST",
    "BG-25[1]/BG-26/BT-134": "2028-01-10", "BG-25[1]/BG-26/BT-135": "2028-01-20",
    "BG-25[1]/BG-27[1]/BT-136": "6.00", "BG-25[1]/BG-27[1]/BT-137": "60.00", "BG-25[1]/BG-27[1]/BT-138": "10",
    "BG-25[1]/BG-27[1]/BT-139": "Line rebate", "BG-25[1]/BG-27[1]/BT-140": "95",
    "BG-25[1]/BG-28[1]/BT-141": "11.00", "BG-25[1]/BG-28[1]/BT-142": "44.00",
    "BG-25[1]/BG-28[1]/BT-143": "25",
    "BG-25[1]/BG-28[1]/BT-144": "Packing", "BG-25[1]/BG-28[1]/BT-145": "PC",
    "BG-25[1]/BG-29/BT-146": "60.00", "BG-25[1]/BG-29/BT-147": "7.00", "BG-25[1]/BG-29/BT-148": "67.00",
    "BG-25[1]/BG-29/BT-149": "2", "BG-25[1]/BG-29/BT-150": "H87",
    "BG-25[1]/BG-30/BT-151": "S", "BG-25[1]/BG-30/BT-152": "19",
    "BG-25[1]/BG-31/BT-153": "Item", "BG-25[1]/BG-31/BT-154": "Item text",
    "BG-25[1]/BG-31/BT-155": "SELLERITEM",
    "BG-25[1]/BG-31/BT-156": "BUYERITEM", "BG-25[1]/BG-31/BT-157": ("4000001000036", {"scheme": "0160"}),
    "BG-25[1]/BG-31/BT-158[1]": ("CLASS1", {"scheme": "HS", "version": "2022"}),
    "BG-25[1]/BG-31/BT-158[2]": ("CLASS2", {"scheme": "STI"}),
    "BG-25[1]/BG-31/BT-159": "IT",
    "BG-25[1]/BG-31/BG-32[1]/BT-160": "Colour", "BG-25[1]/BG-31/BG-32[1]/BT-161": "Blue",
}
# These exclude a term above (BR-CO-03) or need another VAT category: written in a second run.
OTHERS = {"BT-8": "35", "BG-23[1]/BT-120": "Exempt because", "BG-23[1]/BT-121": "VATEX-EU-132-1A"}


def invoice(values: dict, **changes) -> MappedInvoice:
    """changes: BT_3="381" replaces a value at invoice level, None removes it."""
    values = {**values, **{key.replace("_", "-"): value for key, value in changes.items()}}
    findings = []
    for path, value in values.items():
        target, attrs = value if isinstance(value, tuple) else (value, {})
        term = path.split("/")[-1].split("[")[0]
        status = Status.MISSING if target is None else Status.ONE_TO_ONE
        findings.append(Finding(term, path, status, target, attrs=dict(attrs)))
    return MappedInvoice("1", "D01B", findings)


def written(values: dict, **changes) -> etree._Element:
    return etree.fromstring(to_ubl(invoice(values, **changes)))


def text(root: etree._Element, path: str) -> str:
    [node] = root.xpath(path, namespaces=NS)
    return node if isinstance(node, str) else node.text


def pieces(root: etree._Element) -> list[str]:
    """Every text and attribute value in the document."""
    found = []
    for element in root.iter():
        found += element.attrib.values()
        if element.text and element.text.strip():
            note = re.fullmatch(r"#(\w+)#(.*)", element.text) if element.tag.endswith("}Note") else None
            found += note.groups() if note else [element.text]
    return sorted(found)


@cache
def official_rules():
    processor = PySaxonProcessor(license=False)
    sheet = vendor_dir() / "en16931/ubl/xslt/EN16931-UBL-validation.xslt"
    return processor, processor.new_xslt30_processor().compile_stylesheet(stylesheet_file=str(sheet))


def broken_rules(xml: bytes) -> set[str]:
    processor, rules = official_rules()
    svrl = rules.transform_to_string(xdm_node=processor.parse_xml(xml_text=xml.decode()))
    report = etree.fromstring(svrl.encode())
    assert len(report.findall(f".//{SVRL}fired-rule")) > 20
    return {failed.get("id") for failed in report.iter(f"{SVRL}failed-assert")}


# --- completeness

def test_every_term_has_a_place_at_its_path():
    assert set(PLACES) == {path_pattern(t) for t in TERMS if t != "BT-4"}


def test_the_examples_here_use_every_path():
    assert {pattern_of(path) for path in FULL | OTHERS} == set(PLACES)


@pytest.mark.parametrize("code", ["380", "381"])
def test_every_value_is_written_exactly_once(code):
    values = {**FULL, "BT-3": code}
    markers = ["false"] * 3 + ["true"] * 2 + ["VAT"] * 7 + ["FC", "130", "130", "SEPA"]
    currency = ["EUR"] * (6 + 7 + 2 + 1 + 4 + 3) + ["SEK"]
    expected = []
    for value in values.values():
        expected += [value[0], *value[1].values()] if isinstance(value, tuple) else [value]
    extra = ["50"] if code == "381" else []  # document type of the project reference
    assert pieces(written(values)) == sorted(expected + markers + currency + extra)


# --- official rules

@pytest.mark.parametrize("code", ["380", "381"])
def test_official_rules_pass_on_the_full_invoice(code):
    assert broken_rules(to_ubl(invoice(FULL, BT_3=code))) == set()


def test_official_rules_pass_with_an_exemption_and_a_tax_point_code():
    values = {path: value for path, value in FULL.items() if not path.startswith(("BG-20", "BG-21"))}
    values |= {"BT-7": None, "BG-22/BT-107": None, "BG-22/BT-108": None, "BG-22/BT-109": "95.00",
               "BG-22/BT-110": "0.00", "BG-22/BT-111": "0.00", "BG-22/BT-112": "95.00",
               "BG-22/BT-115": "70.15",
               "BG-23[1]/BT-116": "95.00", "BG-23[1]/BT-117": "0.00", "BG-23[1]/BT-118": "E",
               "BG-23[1]/BT-119": "0", "BG-25[1]/BG-30/BT-151": "E", "BG-25[1]/BG-30/BT-152": "0", **OTHERS}
    root = written(values)
    assert broken_rules(etree.tostring(root)) == set()
    assert text(root, "cac:InvoicePeriod/cbc:DescriptionCode") == "35"
    assert text(root, "//cbc:TaxExemptionReason") == "Exempt because"
    assert text(root, "//cbc:TaxExemptionReasonCode") == "VATEX-EU-132-1A"


def test_a_gap_stays_a_gap_and_the_official_rules_see_it():
    xml = to_ubl(invoice(FULL, **{"BT-1": None, "BG-4/BT-27": None, "BG-22/BT-115": None}))
    assert {"BR-02", "BR-06", "BR-15"} <= broken_rules(xml)
    assert b"RegistrationName>Seller GmbH" not in xml and b"PayableAmount" not in xml


# --- placement and order against the official examples

CASES = "xrechnung-testsuite/src/test/technical-cases/cius/01.0{}_comprehensive_test_{}.xml"


def tree(name: str) -> etree._Element:
    return etree.parse(str(vendor_dir() / name)).getroot()


def values_marked(cii: etree._Element) -> dict[str, set[str]]:
    """BT number -> the values that the CII example marks with it."""
    marked: dict[str, set[str]] = {}
    for comment in cii.iter(etree.Comment):
        node = comment.getnext()
        for term in re.findall(r"\bBT-\d+\b(?!-)", comment.text):
            while node is not None and not isinstance(node.tag, str):
                node = node.getnext()
            for leaf in node.iter() if node is not None else []:
                if isinstance(leaf.tag, str) and leaf.text and leaf.text.strip():
                    value = leaf.text.strip()
                    if leaf.get("format") == "102":
                        value = f"{value[:4]}-{value[4:6]}-{value[6:]}"
                    marked.setdefault(term, set()).update({value, *leaf.attrib.values()})
    return marked


def ubl_values(root: etree._Element, place: str) -> list[str]:
    path = re.sub(r"#[^/]*", "", re.sub(r"#allowance[^/]*", "[cbc:ChargeIndicator='false']",
                                        re.sub(r"#charge[^/]*", "[cbc:ChargeIndicator='true']", place)))
    return [n if isinstance(n, str) else n.text or "" for n in root.xpath(path, namespaces=NS)]


# Not comparable in the twins; the official rule that names the term is bound to the element in this file.
CONFIRMED_BY_RULE = {
    "BT-8": ("BR-CO-03", "cac:InvoicePeriod/cbc:DescriptionCode"),  # the twins use two code lists: 3 and 5
    "BT-44": ("BR-07", "cac:AccountingCustomerParty/cac:Party/cac:PartyLegalEntity/cbc:RegistrationName"),
    "BT-45": ("UBL-SR-40", "cac:AccountingCustomerParty/cac:Party/cac:PartyName/cbc:Name"),
    # The UBL twins have the two buyer names the wrong way round: "[Buyer trading name]" as RegistrationName.
    "BT-61": ("UBL-SR-21", "cac:PartyLegalEntity/cbc:CompanyID"),
    "BT-114": ("BR-CO-16", "cbc:PayableRoundingAmount"),
}


def comparable(value: str) -> str:
    value = value.strip()
    return str(Decimal(value).normalize()) if re.fullmatch(r"\d+\.\d+", value) else value


def test_places_agree_with_the_official_ubl_and_cii_twins():
    """The CII example says which value is BT-n; the UBL twin must have that value where PLACES puts BT-n."""
    confirmed = set()
    for number in (1, 2, 3, 4):
        ubl, marked = tree(CASES.format(number, "ubl")), values_marked(tree(CASES.format(number, "uncefact")))
        for pattern, place in PLACES.items():
            term = pattern.split("/")[-1].removesuffix("[]")
            found = ubl_values(ubl, place)
            if term in ("BT-21", "BT-22"):
                found = [value.split("#", 2)[1 if term == "BT-21" else 2] for value in found]
            if {comparable(v) for v in marked.get(term, ())} & {comparable(v) for v in found}:
                confirmed.add(term)
    assert TERMS.keys() - {"BT-4"} - confirmed == CONFIRMED_BY_RULE.keys()


@pytest.mark.parametrize("term", CONFIRMED_BY_RULE)
def test_the_other_places_agree_with_the_official_rules(term):
    rule, element = CONFIRMED_BY_RULE[term]
    folder = vendor_dir() / "en16931/ubl/schematron/UBL"
    bindings = "".join((folder / f"EN16931-UBL-{part}.sch").read_text("utf-8")
                       for part in ("model", "syntax"))
    [binding] = re.findall(rf'<param name="{rule}" value="([^"]*)"', bindings)
    assert element in binding
    place = re.sub(r"#[^/]*", "", next(p for t, p in PLACES.items() if t.endswith(term)))
    assert place.endswith(element)


def test_credit_note_places_agree_with_the_official_examples():
    due = tree("xrechnung-schematron/test/instances/ubl-cn/ubl-cn-br-tmp-6-test.xml")
    comment = next(c for c in due.iter(etree.Comment) if "BT-9:" in c.text or c.text.strip() == "BT-9")
    assert comment.getparent().tag == f"{{{NS['cac']}}}PaymentMeans"
    root = written(FULL, BT_3="381")
    assert text(root, "cac:PaymentMeans/cbc:PaymentDueDate") == "2028-02-28"
    guide = (vendor_dir() / "en16931/test/testfiles/CreditNote-Max_content.xml").read_text("utf-8")
    assert re.search(r"project reference it is placed in AdditionalDocumentRef.{,200}?>50<", guide, re.S)
    assert text(root, "cac:AdditionalDocumentReference[cbc:DocumentTypeCode='50']/cbc:ID") == "PROJECT"
    assert not root.xpath("cbc:DueDate | cac:ProjectReference", namespaces=NS)
    assert text(root, "cac:CreditNoteLine/cbc:CreditedQuantity") == "3"


# One test file has InvoicePeriod before LineExtensionAmount in a credit note line; 87 other places do not.
MISORDERED = {"ubl-cn-br-de-tmp-32-bg-26-test.xml"}


def test_element_order_agrees_with_the_official_examples():
    folders = ("xrechnung-testsuite/src/test", "xrechnung-schematron/test/instances/ubl-cn",
               "en16931/ubl/examples", "en16931/test/testfiles")
    seen, misordered = 0, set()
    for path in sorted(p for folder in folders for p in (vendor_dir() / folder).rglob("*.xml")):
        root = etree.parse(str(path)).getroot()
        if not root.tag.endswith(("Invoice-2}Invoice", "CreditNote-2}CreditNote")):
            continue
        for parent in root.iter(etree.Element):
            order = ORDER.get(etree.QName(parent).localname, [])
            positions = [order.index(name) for child in parent.iterchildren(etree.Element)
                         if (name := etree.QName(child).localname) in order]
            if positions != sorted(positions):
                misordered.add(path.name)
            seen += len(positions) > 1
    assert misordered == MISORDERED
    assert seen > 1000


def test_credit_note_codes_are_the_official_list():
    rules = (vendor_dir() / "en16931/ubl/schematron/codelist/EN16931-UBL-codes.sch").read_text("utf-8")
    [codes] = re.findall(r"self::cbc:CreditNoteTypeCode and .*?contains\(' ([\d ]+) '", rules)
    assert set(codes.split()) == CREDIT_NOTE_CODES


# --- read back by the independent reader (tests/support, shares no code with src/)

def as_pairs(values: dict) -> dict[str, tuple[str, dict[str, str]]]:
    return {path: value if isinstance(value, tuple) else (value, {}) for path, value in values.items()}


@pytest.mark.parametrize("code", ["380", "381"])
@pytest.mark.parametrize("changes", [{}, {**OTHERS, "BT-7": None, "BG-16/BG-17[2]/BT-84": "DE1"}])
def test_the_independent_reader_reads_back_every_value(code, changes):
    values = {path: value for path, value in {**FULL, **changes, "BT-3": code}.items() if value is not None}
    assert read_ubl(to_ubl(invoice(values))) == as_pairs(values)


OFFICIAL = sorted(p for folder in ("en16931/ubl/examples",
                                   "xrechnung-testsuite/src/test/business-cases/standard",
                                   "xrechnung-testsuite/src/test/technical-cases")
                  for p in (vendor_dir() / folder).rglob("*") if p.suffix.lower() == ".xml"
                  and not p.name.endswith("_uncefact.xml"))


@pytest.mark.parametrize("path", OFFICIAL, ids=lambda p: p.name)
def test_official_invoices_survive_reading_writing_and_reading(path):
    before = read_ubl(path)
    values = {place: value for place, value in before.items() if value[0].strip()}
    assert read_ubl(to_ubl(invoice(values))) == values


# --- details

def test_notes_carry_the_subject_code():
    notes = [n.text for n in written(FULL).findall("cbc:Note", NS)]
    assert notes == ["#AAI#First note", "Second note"]


def test_tax_numbers_go_to_different_schemes():
    scheme = "cac:AccountingSupplierParty//cac:PartyTaxScheme[cac:TaxScheme/cbc:ID{}'VAT']/cbc:CompanyID"
    root = written(FULL)
    assert text(root, scheme.format("=")) == "DE111111125"
    assert text(root, scheme.format("!=")) == "201/123/12340"


def test_currency_comes_from_bt5_and_bt6_and_is_never_guessed():
    root = written(FULL)
    assert text(root, "cac:TaxTotal[cac:TaxSubtotal]/cbc:TaxAmount/@currencyID") == "EUR"
    assert text(root, "cac:TaxTotal[not(cac:TaxSubtotal)]/cbc:TaxAmount/@currencyID") == "SEK"
    without = {path: value for path, value in FULL.items() if path not in ("BT-5", "BT-6", "BG-22/BT-111")}
    assert not written(without).xpath("//@currencyID")


def test_a_second_credit_transfer_repeats_code_and_reference_but_not_the_name():
    root = written({**FULL, "BG-16/BG-17[2]/BT-84": "DE88100900001234567892"})
    first, second = root.findall("cac:PaymentMeans", NS)
    assert text(second, "cbc:PaymentMeansCode") == "30"
    assert not second.find("cbc:PaymentMeansCode", NS).attrib
    assert text(second, "cbc:PaymentID") == "PAYREF"
    assert text(second, "cac:PayeeFinancialAccount/cbc:ID") == "DE88100900001234567892"
    assert broken_rules(etree.tostring(root)) == set()


def test_lines_keep_their_order_and_their_parts():
    lines = written({f"BG-25[{n}]/{term}": f"{name} {n}" for n in (10, 2, 1)
                     for term, name in (("BG-31/BT-153", "name"), ("BT-126", "id"))})
    assert [(text(line, "cbc:ID"), text(line, "cac:Item/cbc:Name")) for line in lines] \
        == [("id 1", "name 1"), ("id 2", "name 2"), ("id 10", "name 10")]


def test_sales_order_without_purchase_order_leaves_the_order_number_empty():
    reference = written({"BT-14": "SO"}).find("cac:OrderReference", NS)
    assert [child.text for child in reference] == [None, "SO"]


def test_an_added_constant_is_written_like_any_other():
    finding = Finding("BT-24", "BG-2/BT-24", Status.DIFFERENT_FORM, "urn:x", note="added", added_by_tool=True)
    assert b"<cbc:CustomizationID>urn:x<" in to_ubl(MappedInvoice("1", "D01B", [finding]))


def test_nothing_in_nothing_out():
    assert len(etree.fromstring(to_ubl(invoice({"BT-1": None, "BT-999": None})))) == 0


@pytest.mark.parametrize(("values", "path"), [
    ({"BT-4": "x"}, "BT-4"),
    ({"BG-25/BT-126": "1"}, "BG-25/BT-126"),                      # index missing
    ({"BG-4/BT-29": "1"}, "BG-4/BT-29"),
    ({"BG-5/BT-35": "x"}, "BG-5/BT-35"),                          # group chain not in full
    ({"BT-1[1]": "1"}, "BT-1[1]"),
    ({"BT-1": " "}, "BT-1"),
    ({"BT-1": "a\x00b"}, "BT-1"),
    ({"BT-1": ("1", {"scheme": "x"})}, "BT-1"),                   # no place for the scheme
    ({"BG-25[1]/BT-130": "H87"}, "BG-25[1]/BT-130"),              # unit without a quantity
    ({"BG-25[1]/BG-29/BT-150": "H87"}, "BG-25[1]/BG-29/BT-150"),
    ({"BG-16/BT-82": "Transfer"}, "BG-16/BT-82"),
    ({"BG-1[1]/BT-21": "A#"}, "BG-1[1]/BT-21"),
    ({"BG-1[1]/BT-22": "#AAI#text"}, "BG-1[1]/BT-22"),
    ({"BT-5": "EUR", "BG-22/BT-112": ("1", {"currency": "USD"})}, "BG-22/BT-112"),
    ({"BG-25[1]/BT-129": ("1", {"unit": "KGM"})}, "BG-25[1]/BT-129"),
    ({"BT-5": "EUR", "BG-22/BT-111": "1"}, "BG-22/BT-111"),       # looks like BT-110 without BT-6
    ({"BT-5": "EUR", "BT-6": "EUR", "BG-22/BT-111": "1"}, "BG-22/BT-111"),
])
def test_what_cannot_be_written_is_an_error_that_names_the_path(values, path):
    with pytest.raises(UblError, match="^" + re.escape(path) + ":"):
        to_ubl(invoice(values))


def test_the_same_path_twice_and_a_wrong_term_are_errors():
    one = Finding("BT-1", "BT-1", Status.ONE_TO_ONE, "1")
    with pytest.raises(UblError, match="^BT-1: given twice"):
        to_ubl(MappedInvoice("1", "D01B", [one, one]))
    with pytest.raises(UblError, match="^BT-1:"):
        to_ubl(MappedInvoice("1", "D01B", [Finding("BT-2", "BT-1", Status.ONE_TO_ONE, "1")]))


# BT-111 depends on BT-5 and BT-6, which would be equal here
ELEMENT_PATHS = sorted(path for path in FULL if "/@" not in PLACES[pattern_of(path)] and "BT-111" not in path)


@settings(max_examples=60, deadline=None)
@given(st.sets(st.sampled_from(ELEMENT_PATHS)),
       st.text(st.characters(exclude_categories=["Cs", "Cc"], exclude_characters="#\ufffe\uffff"), min_size=1)
       .filter(str.strip))
def test_any_selection_of_terms_keeps_every_value(paths, value):
    root = etree.fromstring(to_ubl(invoice({path: value for path in paths - {"BT-3"}})))
    texts = [element.text or "" for element in root.iter()] + root.xpath("//@listID")
    assert sum(t.replace("#", "").count(value) if t.startswith("#") else t == value for t in texts) \
        >= len(paths - {"BT-3"})
