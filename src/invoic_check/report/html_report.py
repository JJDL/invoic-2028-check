from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from ..legal import SOURCES, TITLES
from ..model import PASSING, Verdict
from ..pipeline import InvoiceResult
from . import common

_ENV = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=True,
                   undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
_ENV.filters.update(place=common.place, in_words=common.in_words)
_RESULTS = {Verdict.EXTRACTABLE: "passed", Verdict.NOT_EXTRACTABLE: "missing or contradictory",
            Verdict.NEEDS_PERSON: "needs a person"}


def html_report(results: list[InvoiceResult], name: str = "") -> str:
    invoices = []
    for r in results:
        required, findings = common.required_paths(r), common.in_order(r.invoice.findings)
        invoices.append({
            "r": r, "heading": common.heading(r), "reason": common.summary(r), "findings": findings,
            "verdict": common.VERDICTS[r.verdict], "open": common.open_checks(r), "required": required,
            # NOT_APPLICABLE is in PASSING, so these are exactly the terms with a problem
            "unclear": [f for f in findings if f.status not in PASSING and f.path not in required],
        })
    return _ENV.get_template("report.html").render(
        file=name,
        invoices=invoices,
        titles=TITLES,
        results=_RESULTS,
        sources=SOURCES,
        disclaimer=common.DISCLAIMER,
        rules_note=common.RULES_NOTE,
    )
