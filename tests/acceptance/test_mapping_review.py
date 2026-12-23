"""Faults found in the review of M0-3 (rulings 47, 48, 58) that no official sample shows."""

import base64

import pytest
from tests.acceptance.test_m0_d01b import check, edit
from tests.acceptance.test_verdict_unsafe import NOTE

from invoic_check.model import Status
from invoic_check.pipeline import check_file


def with_objects(*objects: bytes, mime: str = "application/octet-stream") -> bytes:
    text = edit(("INVOIC:D:01B:UN", "INVOIC:D:14B:UN"), (NOTE, NOTE + "EFI+a.bin:Anlage'\nRFF+ATS:D1'\n"))
    head, tail = text.split(b"UNZ+", 1)
    parts = b"".join(
        b"UNO+P%d+1:D1+13:%s+%d'%sUNP+%d+P%d'" % (i, mime.encode(), len(o), o, len(o), i)
        for i, o in enumerate(objects, 1)
    )
    return head + parts + b"UNZ+" + tail


@pytest.mark.parametrize("content", [b"HELLOWORLDHELLOWORLD", b"HELLOWORLDHELLOWO",
                                     b"1234567890 1234567890\n4711 0815\n", b"%PDF-1.7 \x00\xff"])
def test_an_attachment_decodes_to_its_own_bytes(content):
    found = check_file(with_objects(content))[0].invoice.at("BG-24[1]/BT-125")
    assert found is not None and base64.b64decode(found.target, validate=True) == content


def test_two_objects_for_one_document_are_a_conflict():
    result = check_file(with_objects(b"first object", b"second object"))[0]
    found = [f for f in result.invoice.findings if f.path == "BG-24[1]/BT-125"]
    assert [f.status for f in found] == [Status.CONFLICTING]


def test_an_unknown_document_type_is_ambiguous():
    f = check(edit(("BGM+380+", "BGM+999+"))).invoice.at("BT-3")
    assert f.status is Status.AMBIGUOUS and f.target is None and "999" in f.note


def test_a_document_type_of_a_newer_directory_passes_with_a_warning():
    """261, self-billed credit note, is in the 1001 list of D.01B and D.14B but not of D.96A (ruling 60)."""
    text = (b"UNB+UNOC:3+A+B+280101:1200+I1'UNH+1+INVOIC:D:96A:UN'BGM+261+N1+9'DTM+137:20280103:102'"
            b"UNS+S'MOA+9:1'UNT+6+1'UNZ+1+I1'")
    inv = check(text).invoice
    f = inv.at("BT-3")
    assert (f.status, f.target) == (Status.DIFFERENT_FORM, "261") and "D96A" in f.note
    assert any("261" in w for w in inv.warnings)


def test_a_scheme_taken_from_a_code_is_explained():
    f = check(edit()).invoice.at("BG-4/BT-29[1]")
    assert f.attrs["scheme"] == "0088" and "0088" in f.note
