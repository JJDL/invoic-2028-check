"""Run the official EN 16931 rules (the unmodified XSLT from vendor/) on UBL or CII invoices.

The input is untrusted. Saxon's own parser would follow external entities, so lxml reads the input first,
anything with a DOCTYPE is refused, and Saxon only ever sees lxml's re-serialised copy.
"""
from __future__ import annotations

import os
import threading
from functools import cache

from lxml import etree
from saxonche import PySaxonApiError, PySaxonProcessor, PyXsltExecutable

from .model import RuleHit
from .paths import vendor_dir

_SVRL = "{http://purl.oclc.org/dsdl/svrl}"
_UBL = "urn:oasis:names:specification:ubl:schema:xsd:"
_UBL_ROOTS = frozenset({f"{{{_UBL}Invoice-2}}Invoice", f"{{{_UBL}CreditNote-2}}CreditNote"})
_CII_ROOTS = frozenset({"{urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100}CrossIndustryInvoice"})
_SEVERITIES = frozenset({"fatal", "warning"})

# Saxon objects are shared by all threads, so one thread uses them at a time. The lock is also held across a
# fork: a worker process never inherits a half-finished run or a lock that nobody will release.
_lock = threading.Lock()
if hasattr(os, "register_at_fork"):
    os.register_at_fork(before=_lock.acquire, after_in_parent=_lock.release, after_in_child=_lock.release)


class RulesError(Exception):
    """The rules could not be applied. This is never the same as "no rule failed"."""


def check_ubl(xml: bytes) -> list[RuleHit]:
    """Failed official rules for a UBL Invoice or CreditNote; an empty list means that all passed."""
    return _check(xml, "ubl/xslt/EN16931-UBL-validation.xslt", _UBL_ROOTS)


def check_cii(xml: bytes) -> list[RuleHit]:
    """Failed official rules for a CII CrossIndustryInvoice; an empty list means that all passed."""
    return _check(xml, "cii/xslt/EN16931-CII-validation.xslt", _CII_ROOTS)


def _check(xml: bytes, stylesheet: str, roots: frozenset[str]) -> list[RuleHit]:
    text = _safe_text(xml, roots)
    path = str((vendor_dir() / "en16931" / stylesheet).resolve())
    with _lock:
        try:
            processor, executable = _compiled(path)
            svrl = executable.transform_to_string(xdm_node=processor.parse_xml(xml_text=text))
        except PySaxonApiError as exc:
            raise RulesError(f"the official rules stopped with an error: {exc}") from exc
    if not svrl:
        raise RulesError("the official rules returned no report")
    return _read_svrl(svrl.encode("utf-8"))


def _safe_text(xml: bytes, roots: frozenset[str]) -> str:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml, parser)
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise RulesError(f"not well-formed XML: {exc}") from exc
    if root.getroottree().docinfo.internalDTD is not None:
        raise RulesError("XML with a DOCTYPE is refused")
    if root.tag not in roots:
        raise RulesError(f"these rules do not handle the root element {root.tag}")
    return etree.tostring(root, encoding="unicode")


@cache
def _compiled(path: str) -> tuple[PySaxonProcessor, PyXsltExecutable]:
    """Compile once per process. Call only while holding the lock."""
    processor = PySaxonProcessor(license=False)
    return processor, processor.new_xslt30_processor().compile_stylesheet(stylesheet_file=path)


def _read_svrl(svrl: bytes) -> list[RuleHit]:
    root = etree.fromstring(svrl)
    if root.find(f".//{_SVRL}fired-rule") is None:
        raise RulesError("no official rule was applied to this document")
    hits = []
    for failed in root.iter(f"{_SVRL}failed-assert"):
        rule, severity = failed.get("id"), failed.get("flag")
        if not rule or severity not in _SEVERITIES:
            raise RulesError(f"unexpected entry in the rule report: id={rule!r}, flag={severity!r}")
        text = " ".join("".join(failed.itertext()).split())
        hits.append(RuleHit(rule, severity, failed.get("location", ""), text))
    return hits
