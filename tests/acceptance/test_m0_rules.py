"""Acceptance tests for unit M0-1: the official EN 16931 rules, run unmodified.

Expected values come from the rule text in vendor/en16931/{ubl,cii}/schematron/preprocessed and from the
unit tests that the rules' authors ship in vendor/en16931/test. None was read off our own output.
"""
import hashlib
import importlib
import os
import subprocess
from collections import Counter
from pathlib import Path

import pytest
from lxml import etree

ROOT = Path(__file__).resolve().parents[2]
VENDOR = Path(os.environ.get("INVOIC_VENDOR", ROOT / "vendor"))
EN = VENDOR / "en16931"
UBL = EN / "ubl/examples"
CII = EN / "cii/examples"

NS = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
}
PINS = {  # LICENSES.md and the project brief
    "en16931": "07682d7185214989c903923664ae5cf233b4cf31",
    "xrechnung-testsuite": "1ce1dafffd035e5ce59a7ab0d3bf44ac14af16c9",
    "xrechnung-schematron": "7e3ddbe224674427fd174a8406635708b0d50ed1",
    "edifact-mapping": "c875cda084bcfa6d885652756077464c12d78c72",
}
# `git ls-tree 07682d7 ubl/xslt/ cii/xslt/` in ConnectingEurope/eInvoicing-EN16931
XSLT_BLOBS = {
    "ubl/xslt/EN16931-UBL-validation.xslt": "764655a47dd0ead2fbdb65b8a1a14fffaa33c89b",
    "cii/xslt/EN16931-CII-validation.xslt": "e2e83e235bcdaaeb04cced3008690087fae5f97b",
}


@pytest.fixture
def rules():
    return importlib.import_module("invoic_check.rules")


def fatal(hits):
    return Counter(h.rule for h in hits if h.severity == "fatal")


def git(repo, *args):
    command = ["git", "-C", str(VENDOR / repo), *args]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


# --- the rule files are the official ones ---------------------------------------------------------------

@pytest.mark.parametrize("repo", PINS)
def test_vendor_is_at_the_pinned_commit(repo):
    """Catches rules or samples taken from another version."""
    assert git(repo, "rev-parse", "HEAD") == PINS[repo]


@pytest.mark.parametrize("repo", PINS)
def test_fetch_script_names_the_pinned_commit(repo):
    """Catches a fetch script that follows a moving branch."""
    assert PINS[repo][:7] in (ROOT / "scripts/fetch_vendor.sh").read_text()


@pytest.mark.parametrize("path", XSLT_BLOBS)
def test_stylesheet_is_unmodified(path):
    """Catches an edited stylesheet: the git blob id is computed here from the bytes on disk."""
    data = (EN / path).read_bytes()
    blob = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    assert blob == XSLT_BLOBS[path] == git("en16931", "rev-parse", f"{PINS['en16931']}:{path}")


# --- good files pass --------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", [f"example{i}" for i in range(1, 11)] + ["creditnote1"])
def test_official_ubl_examples_have_no_fatal_hit(rules, name):
    """Catches a runner that reports rules as broken when they hold."""
    assert fatal(rules.check_ubl((UBL / f"ubl-tc434-{name}.xml").read_bytes())) == {}


@pytest.mark.parametrize("i", range(1, 10))
def test_official_cii_examples_have_no_fatal_hit(rules, i):
    assert fatal(rules.check_cii((CII / f"CII_example{i}.xml").read_bytes())) == {}


# --- one change breaks exactly the rules whose text says so -----------------------------------------------

def mutate(path, xpath, value):
    """Set the text of the one node found, or remove it when value is None."""
    root = etree.parse(str(path)).getroot()
    nodes = root.xpath(xpath, namespaces=NS)
    assert len(nodes) == 1, f"{xpath} must select exactly one node"
    if value is None:
        nodes[0].getparent().remove(nodes[0])
    else:
        assert nodes[0].text != value
        nodes[0].text = value
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


TOTAL = "cac:LegalMonetaryTotal/cbc:"
SELLER = "cac:AccountingSupplierParty/cac:Party/"
BUYER = "cac:AccountingCustomerParty/cac:Party/"
# Example 4: lines 1000 + 500 (25 %) + 2500 (12 %) = 4000; VAT 375 + 300 = 675; gross 4675; nothing prepaid.
MUTATIONS = [
    ("example4", TOTAL + "PayableAmount", "4675.01", {"BR-CO-16"}),            # payable <> gross 4675.00
    # <> 4000+675; <> payable
    ("example4", TOTAL + "TaxInclusiveAmount", "4676.00", {"BR-CO-15", "BR-CO-16"}),
    # <> 4000; 4001+675<>4675
    ("example4", TOTAL + "TaxExclusiveAmount", "4001.00", {"BR-CO-13", "BR-CO-15"}),
    # <> sum of lines; <> net
    ("example4", TOTAL + "LineExtensionAmount", "4001.00", {"BR-CO-10", "BR-CO-13"}),
    # 2600 at 12 % against a taxable amount of 2500, and lines now add up to 4100
    ("example4", "cac:InvoiceLine[3]/cbc:LineExtensionAmount", "2600.00", {"BR-CO-10", "BR-S-08"}),
    # <> 375+300; 4000+676<>4675
    ("example4", "cac:TaxTotal/cbc:TaxAmount", "676.00", {"BR-CO-14", "BR-CO-15"}),
    # 1500 x 25 % = 375, the rule allows less than 1.00 difference; and 380 + 300 <> 675
    ("example4", "cac:TaxTotal/cac:TaxSubtotal[1]/cbc:TaxAmount", "380.00",
     {"BR-CO-14", "BR-CO-17", "BR-S-09"}),
    ("example4", "cbc:ID", "", {"BR-02"}),
    ("example4", "cbc:IssueDate", None, {"BR-03"}),
    ("example4", "cbc:InvoiceTypeCode", None, {"BR-04"}),
    # not in ISO 4217, and no VAT total is given in that currency
    ("example4", "cbc:DocumentCurrencyCode", "XYZ", {"BR-CL-04", "BR-CO-15"}),
    ("example4", SELLER + "cac:PartyLegalEntity/cbc:RegistrationName", None, {"BR-06"}),
    ("example4", BUYER + "cac:PostalAddress", None, {"BR-10"}),
    ("example4", BUYER + "cac:PostalAddress/cac:Country", None, {"BR-11"}),
    # standard rate, no seller VAT ID
    ("example4", SELLER + "cac:PartyTaxScheme", None, {"BR-S-02"}),
    ("example4", "cac:InvoiceLine[1]/cac:Item/cbc:Name", None, {"BR-25"}),
    # quantity and its unit
    ("example4", "cac:InvoiceLine[2]/cbc:InvoicedQuantity", None, {"BR-22", "BR-23"}),
    ("example2", TOTAL + "PrepaidAmount", "999.00", {"BR-CO-16"}),             # 1801.78 - 999 <> 801.78
    ("example2", "cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory[cbc:ID='E']/cbc:TaxExemptionReason", None,
     {"BR-E-10"}),                                                            # exempt without a reason
    ("example7", "cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:TaxExemptionReason", None, {"BR-O-10"}),
    ("creditnote1", TOTAL + "PayableAmount", "1.00", {"BR-CO-16"}),            # gross 100.11
]


@pytest.mark.parametrize(("name", "xpath", "value", "expected"), MUTATIONS,
                         ids=[f"{n}-{'+'.join(sorted(e))}-{i}" for i, (n, _, _, e) in enumerate(MUTATIONS)])
def test_one_change_triggers_exactly_the_named_rules(rules, name, xpath, value, expected):
    """Catches lost hits, extra hits, a wrong severity and a runner that never reports anything."""
    hits = rules.check_ubl(mutate(UBL / f"ubl-tc434-{name}.xml", xpath, value))
    assert set(fatal(hits)) == expected


def test_a_hit_says_where_and_why(rules):
    """Catches hits without location or official message text; a report needs both."""
    hits = rules.check_ubl(mutate(UBL / "ubl-tc434-example4.xml", TOTAL + "PayableAmount", "4675.01"))
    (hit,) = [h for h in hits if h.rule == "BR-CO-16"]
    assert hit.severity == "fatal"
    assert "LegalMonetaryTotal" in hit.location   # the context node of the rule
    assert "Amount due for payment (BT-115)" in hit.text


@pytest.mark.parametrize(("xpath", "value", "expected"), [
    ("//ram:DuePayableAmount", "1126", {"BR-CO-16"}),            # gross 1125, nothing prepaid
    ("rsm:ExchangedDocument/ram:ID", "", {"BR-02"}),
])
def test_one_change_in_cii(rules, xpath, value, expected):
    assert set(fatal(rules.check_cii(mutate(CII / "CII_example3.xml", xpath, value)))) == expected


# --- the rule authors' own unit tests ---------------------------------------------------------------------
# Format (no README exists; read from the files): testSet > test > assert + one invoice fragment.
# assert holds <success>RULE</success>, <error>RULE</error> or <warning>RULE</warning>. "number" on an error
# is how often the rule fails in that fragment, 1 if absent; "number" on a success counts passes, which a
# list of failures cannot show, so only "no failure" is checked there.

T = "{http://difi.no/xsd/vefa/validator/1.0}"


def official_cases(folder):
    for path in sorted((EN / "test" / folder).glob("*.xml")):
        for i, case in enumerate(etree.parse(str(path)).getroot().findall(T + "test"), 1):
            expected = []
            for node in case.iterfind(f"{T}assert/*"):
                kind = etree.QName(node).localname
                if kind != "description":
                    expected.append((kind, node.text.strip(), int(node.get("number", 1))))
            (doc,) = [e for e in case if isinstance(e.tag, str) and e.tag != T + "assert"]
            doc.tail = None
            yield f"{path.stem}#{i}", etree.tostring(doc, encoding="UTF-8", xml_declaration=True), expected


# Counts of <test> elements, so that a case that stops being read is noticed.
@pytest.mark.parametrize(("folder", "check", "count"), [
    ("Invoice-unit-UBL", "check_ubl", 915),
    ("CreditNote-unit-UBL", "check_ubl", 216),
    ("cii", "check_cii", None),
])
def test_official_unit_tests(rules, folder, check, count):
    """Over 1,100 outside answers. Catches any rule that is lost, invented or miscounted on the way out."""
    wrong, seen = [], 0
    for name, xml, expected in official_cases(folder):
        seen += 1
        hits = getattr(rules, check)(xml)
        for kind, rule, number in expected:
            severities = [h.severity for h in hits if h.rule == rule]
            ok = {
                "success": severities == [],
                "error": severities == ["fatal"] * number,
                "warning": len(severities) >= 1 and set(severities) == {"warning"},
            }[kind]
            if not ok:
                wrong.append(f"{name}: {kind} {rule} x{number}, got {severities}")
    assert seen == count if count else seen > 0
    assert wrong == []


# --- files the rules cannot judge must not look clean -----------------------------------------------------

@pytest.mark.parametrize("xml", [
    b"<order><id>1</id></order>",
    b'<Invoice xmlns="urn:example:wrong"/>',
    b"<Invoice/>",
    b"<Invoice><cbc:ID>1</Invoice>",
    b"UNA:+.?*'UNB+UNOC:3+A+B'",
    b"",
], ids=["unrelated", "wrong-namespace", "no-namespace", "malformed", "edifact", "empty"])
@pytest.mark.parametrize("check", ["check_ubl", "check_cii"])
def test_unjudgeable_input_raises(rules, check, xml):
    """Catches the worst error: no rule ran, and the empty list reads as 'all rules passed'."""
    with pytest.raises(rules.RulesError):
        getattr(rules, check)(xml)


def test_the_other_syntax_raises(rules):
    """A CII file fires a few generic rules of the UBL stylesheet and fails none, so 'did any rule fire' is
    not enough: the root element has to be checked too."""
    with pytest.raises(rules.RulesError):
        rules.check_ubl((CII / "CII_example3.xml").read_bytes())
    with pytest.raises(rules.RulesError):
        rules.check_cii((UBL / "ubl-tc434-example4.xml").read_bytes())


def test_external_entity_does_not_read_a_local_file(rules, tmp_path):
    """The invoice number is nothing but an external entity. If the parser read the file, BR-02 (invoice
    number missing) would not fire. Refusing the file is fine too."""
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET4711")
    xml = (UBL / "ubl-tc434-example4.xml").read_text()
    assert xml.count("<cbc:ID>TOSL110</cbc:ID>") == 1
    xml = xml.replace("<cbc:ID>TOSL110</cbc:ID>", "<cbc:ID>&leak;</cbc:ID>")
    doctype = f'<!DOCTYPE Invoice [<!ENTITY leak SYSTEM "{secret.as_uri()}">]>'
    xml = xml.replace("<Invoice ", doctype + "\n<Invoice ", 1)
    try:
        hits = rules.check_ubl(xml.encode())
    except rules.RulesError as error:
        assert "TOPSECRET4711" not in str(error)
    else:
        assert "BR-02" in fatal(hits)
        assert "TOPSECRET4711" not in repr(hits)


# --- large attachments (found by the reviewer) ----------------------------------------------------------

def _with_attachment(size, payable=None):
    """Official example 4 with BG-24 added in UBL order, i.e. right before the supplier party."""
    tree = etree.parse(UBL / "ubl-tc434-example4.xml")
    cac, cbc = f"{{{NS['cac']}}}", f"{{{NS['cbc']}}}"
    reference = etree.Element(cac + "AdditionalDocumentReference")
    etree.SubElement(reference, cbc + "ID").text = "timesheet"
    binary = etree.SubElement(etree.SubElement(reference, cac + "Attachment"),
                              cbc + "EmbeddedDocumentBinaryObject",
                              mimeCode="application/pdf", filename="timesheet.pdf")
    binary.text = "QUJD" * (size // 4)
    tree.find("cac:AccountingSupplierParty", NS).addprevious(reference)
    if payable:
        tree.find("cac:LegalMonetaryTotal/cbc:PayableAmount", NS).text = payable
    return etree.tostring(tree)


def test_a_large_attachment_does_not_stop_the_rules(rules):
    """Catches a parser limit that calls a valid invoice with a 15 MB attachment malformed."""
    assert fatal(rules.check_ubl(_with_attachment(15_000_000))) == {}
    assert "BR-CO-16" in fatal(rules.check_ubl(_with_attachment(15_000_000, payable="4675.01")))
