from __future__ import annotations

import json
from dataclasses import asdict

from ..legal import SOURCES, TITLES
from ..pipeline import InvoiceResult
from .common import DISCLAIMER, RULES_NOTE, in_order, required_paths, summary, term_name


def json_report(results: list[InvoiceResult], name: str = "") -> str:
    report = {"file": name, "disclaimer": DISCLAIMER, "sources_of_law": SOURCES,
              "invoices": [_invoice(r) for r in results]}
    return json.dumps(report, ensure_ascii=False, indent=1) + "\n"


def _invoice(r: InvoiceResult) -> dict:
    required = required_paths(r)
    return {
        "message_ref": r.invoice.message_ref,
        "directory": r.invoice.directory,
        "invoice_number": r.invoice.value("BT-1"),
        "verdict": r.verdict,
        "reason": summary(r),
        "error": r.error,
        "checks": [{**asdict(c), "title": TITLES.get(c.key, c.key)} for c in r.checks],
        "findings": [{**asdict(f), "name": term_name(f.term), "required_by_law": f.path in required}
                     for f in in_order(r.invoice.findings)],
        "rules": {"note": RULES_NOTE, "ran": r.ubl is not None and r.rules_error is None, "error": r.rules_error,
                  "hits": [asdict(h) for h in r.rule_hits]},
        "warnings": r.invoice.warnings,
        "ubl": r.ubl.decode("utf-8") if r.ubl is not None else None,
    }
