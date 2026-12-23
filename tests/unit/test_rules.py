import multiprocessing
import re
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import pytest

from invoic_check import rules
from invoic_check.paths import vendor_dir
from invoic_check.rules import RulesError, check_cii, check_ubl

UBL_NS = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"


def example(name: str) -> bytes:
    return (vendor_dir() / "en16931" / name).read_bytes()


@pytest.fixture(scope="module")
def ubl() -> bytes:
    return example("ubl/examples/ubl-tc434-example1.xml")


@pytest.fixture(scope="module")
def cii() -> bytes:
    return example("cii/examples/CII_example1.xml")


def without_id(ubl: bytes) -> bytes:
    changed = ubl.replace(b"<cbc:ID>", b"<cbc:UUID>", 1).replace(b"</cbc:ID>", b"</cbc:UUID>", 1)
    assert changed != ubl
    return changed


def fatal(hits):
    return [h for h in hits if h.severity == "fatal"]


def test_good_examples_have_no_fatal_hit(ubl, cii):
    assert fatal(check_ubl(ubl)) == []
    assert fatal(check_ubl(example("ubl/examples/ubl-tc434-creditnote1.xml"))) == []
    assert fatal(check_cii(cii)) == []


def test_hit_carries_id_flag_location_and_text(ubl):
    hit = next(h for h in check_ubl(without_id(ubl)) if h.rule == "BR-02")
    assert hit.severity == "fatal"
    assert hit.location == f"/*:Invoice[namespace-uri()='{UBL_NS}'][1]"
    assert hit.text == "[BR-02]-An Invoice shall have an Invoice number (BT-1)."


def test_cii_hit(cii):
    start, end = b"<ram:DuePayableAmount>", b"</ram:DuePayableAmount>"
    head, rest = cii.split(start, 1)
    changed = head + start + b"1.23" + end + rest.split(end, 1)[1]
    assert "BR-CO-16" in {h.rule for h in fatal(check_cii(changed))}


@pytest.mark.parametrize("xml", [
    b"", b"not xml", b"<a>", b"<a/>", b"<Invoice/>", b'<Invoice xmlns="urn:other"/>',
    f'<wrap><Invoice xmlns="{UBL_NS}"/></wrap>'.encode(),
])
def test_unusable_input_is_an_error(xml):
    with pytest.raises(RulesError):
        check_ubl(xml)
    with pytest.raises(RulesError):
        check_cii(xml)


def test_syntaxes_are_not_interchangeable(ubl, cii):
    with pytest.raises(RulesError, match="root element"):
        check_cii(ubl)
    with pytest.raises(RulesError, match="root element"):
        check_ubl(cii)


def test_bare_root_fails_rules():
    assert fatal(check_ubl(f'<Invoice xmlns="{UBL_NS}"/>'.encode()))


def test_doctype_is_refused(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET")
    for dtd in (f'[<!ENTITY x SYSTEM "{secret.as_uri()}">]', 'SYSTEM "http://127.0.0.1:9/x.dtd"', "[]"):
        with pytest.raises(RulesError, match="DOCTYPE") as err:
            check_ubl(f'<!DOCTYPE Invoice {dtd}><Invoice xmlns="{UBL_NS}"/>'.encode())
        assert "SECRET" not in str(err.value)


def with_payable(ubl: bytes, amount: bytes) -> bytes:
    changed, count = re.subn(rb"(<cbc:PayableAmount[^>]*>)[^<]*", rb"\g<1>" + amount, ubl)
    assert count == 1
    return changed


def test_non_numeric_amount_is_an_error(ubl):
    with pytest.raises(RulesError, match="abc"):
        check_ubl(with_payable(ubl, b"abc"))


def test_warning_hit(ubl):
    changed = ubl.replace(b"<cbc:IssueDate>", b"<cbc:UUID>x</cbc:UUID><cbc:IssueDate>", 1)
    hits = check_ubl(changed)
    assert [(h.rule, h.severity) for h in hits] == [("UBL-CR-005", "warning")]


def test_large_attachment_is_read_and_rules_still_apply(ubl):
    attachment = (
        b"<cac:AdditionalDocumentReference><cbc:ID>A1</cbc:ID><cac:Attachment>"
        b'<cbc:EmbeddedDocumentBinaryObject mimeCode="application/pdf" filename="a.pdf">'
        + b"QUJD" * (15_000_000 // 4)
        + b"</cbc:EmbeddedDocumentBinaryObject></cac:Attachment></cac:AdditionalDocumentReference>"
    )
    supplier = b"<cac:AccountingSupplierParty>"
    large = ubl.replace(supplier, attachment + supplier, 1)
    assert len(large) > 15_000_000
    assert fatal(check_ubl(large)) == []
    assert [h.rule for h in fatal(check_ubl(with_payable(large, b"9.99")))] == ["BR-CO-16"]


def test_size_cap(ubl, monkeypatch):
    monkeypatch.setattr(rules, "MAX_XML_BYTES", len(ubl))
    check_ubl(ubl)
    with pytest.raises(RulesError, match="too large"):
        check_ubl(ubl + b" ")


def test_entity_bomb_in_an_attribute_is_refused():
    levels = "".join(f'<!ENTITY e{i} "{f"&e{i - 1};" * 10}">' for i in range(1, 12))
    dtd = f'<!DOCTYPE Invoice [<!ENTITY e0 "lol">{levels}]>'
    with pytest.raises(RulesError):
        check_ubl(f'{dtd}<Invoice xmlns="{UBL_NS}" a="&e11;"/>'.encode())


def test_non_latin_text_and_encoding(ubl):
    text = ubl.decode("utf-8-sig").replace('encoding="UTF-8"', 'encoding="UTF-16"', 1)
    assert 'encoding="UTF-16"' in text
    assert check_ubl(text.encode("utf-16")) == check_ubl(ubl)


@pytest.mark.parametrize("svrl", [
    '<s:schematron-output xmlns:s="http://purl.oclc.org/dsdl/svrl"/>',
    '<s:schematron-output xmlns:s="http://purl.oclc.org/dsdl/svrl"><s:fired-rule/>'
    '<s:failed-assert id="BR-1"/></s:schematron-output>',
])
def test_report_without_rules_or_flag_is_an_error(svrl):
    with pytest.raises(RulesError):
        rules._read_svrl(svrl.encode())


def test_threads_share_one_compilation(ubl):
    rules._compiled.cache_clear()
    bad = without_id(ubl)
    expected = {ubl: check_ubl(ubl), bad: check_ubl(bad)}
    with ThreadPoolExecutor(8) as pool:
        jobs = [ubl, bad] * 20
        assert list(pool.map(check_ubl, jobs)) == [expected[j] for j in jobs]
    assert rules._compiled.cache_info().misses == 1


@pytest.mark.parametrize("method", multiprocessing.get_all_start_methods())
def test_worker_processes(ubl, method):
    expected = check_ubl(ubl)  # the parent has already used Saxon, the hard case for fork
    with ProcessPoolExecutor(2, mp_context=multiprocessing.get_context(method)) as pool:
        assert list(pool.map(check_ubl, [ubl] * 6, timeout=60)) == [expected] * 6
