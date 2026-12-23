from __future__ import annotations

import csv
import io
import re

from ..model import Source
from ..pipeline import InvoiceResult
from .common import in_order, invoice_name, required_paths, term_name

COLUMNS = ("invoice", "term", "name", "path", "segment", "element", "raw", "target", "status", "note",
           "required_by_law", "added_by_tool")
_PLAIN_NEGATIVE = re.compile(r"-\d+([.,]\d+)?")


def csv_matrix(results: list[InvoiceResult]) -> str:
    """One row per finding and source. A message that was not checked gets one row with the reason."""
    out = io.StringIO()
    writer = csv.DictWriter(out, COLUMNS, restval="", lineterminator="\r\n")
    writer.writeheader()
    for r in results:
        for row in _rows(r):
            writer.writerow({key: _safe(value) for key, value in row.items()})
    return out.getvalue()


def _rows(r: InvoiceResult):
    name, required = invoice_name(r), required_paths(r)
    if r.verdict is None:
        yield {"invoice": name, "note": f"not checked: {r.error}"}
    for f in in_order(r.invoice.findings):
        for source in f.sources or [None]:
            yield {
                "invoice": name,
                "term": f.term,
                "name": term_name(f.term),
                "path": f.path,
                **_place(source),
                "target": f.target or "",
                "status": f.status.value,
                "note": f.note,
                "required_by_law": "yes" if f.path in required else "no",
                "added_by_tool": "yes" if f.added_by_tool else "no",
            }


def _place(source: Source | None) -> dict[str, str]:
    if source is None:
        return {}
    return {"segment": str(source.segment), "element": f"{source.tag} {source.element}", "raw": source.raw}


def _safe(text: str) -> str:
    """A spreadsheet runs a cell that starts like a formula; an apostrophe makes it text."""
    return (
        f"'{text}"
        if text.startswith(("=", "+", "-", "@", "\t", "\r")) and not _PLAIN_NEGATIVE.fullmatch(text)
        else text
    )
