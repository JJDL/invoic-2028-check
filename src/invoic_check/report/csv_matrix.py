from __future__ import annotations

import csv
import io
import re

from ..model import Source
from ..pipeline import InvoiceResult
from .common import DISCLAIMER, in_order, invoice_name, required_paths, term_name

COLUMNS = ("invoice", "verdict", "term", "name", "path", "segment", "element", "raw", "target", "status",
           "note", "required_by_law", "added_by_tool", "notice")
# "=", "+", "-" or "@" at the start of a cell or after a separator, also after blanks; not a plain "-5"
_FORMULA = re.compile(r"(^|[;,\t\r\n])(\s*)(?=[=+@-])(?!-\d+([.,]\d+)?\s*($|[;,]))")


def csv_matrix(results: list[InvoiceResult]) -> str:
    """One row per finding and source. A message that was not checked gets one row with the reason.

    With ";" and a byte order mark, German Excel opens it by double-click (ruling 57)."""
    out = io.StringIO()
    out.write("\ufeff")
    writer = csv.DictWriter(out, COLUMNS, delimiter=";", restval="", lineterminator="\r\n")
    writer.writeheader()
    for r in results:
        for row in _rows(r):
            row |= {"invoice": invoice_name(r), "notice": DISCLAIMER,
                    "verdict": r.verdict.value if r.verdict else "not_checked"}
            writer.writerow({key: _safe(value) for key, value in row.items()})
    return out.getvalue()


def _rows(r: InvoiceResult):
    required = required_paths(r)
    if r.verdict is None:
        yield {"note": f"not checked: {r.error}"}
    for f in in_order(r.invoice.findings):
        for source in f.sources or [None]:
            yield {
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
    return {"segment": str(source.segment), "element": source.element, "raw": source.raw}


def _safe(text: str) -> str:
    """A spreadsheet runs a cell that starts like a formula; an apostrophe makes it text."""
    text = _FORMULA.sub(r"\1'\2", text)
    return f"'{text}" if text.startswith(("\t", "\r")) else text
