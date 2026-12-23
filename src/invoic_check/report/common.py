"""Wording and order that all reports share."""
from __future__ import annotations

import re

from ..legal import ROWS, TITLES
from ..model import Finding, LegalCheck, Verdict
from ..pipeline import InvoiceResult
from ..terms import TERMS

DISCLAIMER = (
    "This report is technical evidence, not tax advice. It shows what can be extracted from the file into "
    "EN 16931. It does not judge whether the supply was taxed correctly."
)
RULES_NOTE = (
    "The official EN 16931 rules check the form of the converted invoice. Their results do not decide the "
    "verdict above."
)
VERDICTS = {Verdict.EXTRACTABLE: "extractable", Verdict.NOT_EXTRACTABLE: "not extractable",
            Verdict.NEEDS_PERSON: "needs a person", None: "not checked"}


def term_name(term: str) -> str:
    return (TERMS[term].name if term in TERMS else None) or term


_PATH = re.compile(r"\b(?:B[GT]-\d+(?:\[\d+\])?/)*BT-\d+(?:\[\d+\])?")
_REPEATED = {"BG-25": "line", "BG-23": "VAT rate", "BG-20": "allowance", "BG-21": "charge"}


def place(path: str) -> str:
    """A path in words: "BG-25[3]/BT-129" -> "Invoiced quantity (BT-129, line 3)"."""
    term = re.findall(r"BT-\d+", path)[-1]
    numbers = [f"{_REPEATED.get(group, 'no.')} {n}" for group, n in re.findall(r"(B[GT]-\d+)\[(\d+)\]", path)]
    name = term_name(term)
    return ", ".join(([term] if name == term else [f"{name} ({term}"]) + numbers) + ")" * (name != term)


def in_words(text: str) -> str:
    """The same for every path inside a sentence."""
    return _PATH.sub(lambda m: place(m.group()) if "/" in m.group() or "[" in m.group() else m.group(), text)


def heading(result: InvoiceResult) -> str:
    kind = "Invoice" if result.kind == "INVOIC" else f"{result.kind} message, not an invoice:"
    return f"{kind} {invoice_name(result)}"


def open_checks(result: InvoiceResult) -> list[LegalCheck]:
    """Checks that did not pass, the worst first."""
    failed = [c for c in result.checks if c.result is not Verdict.EXTRACTABLE]
    return sorted(failed, key=lambda c: c.result is not Verdict.NOT_EXTRACTABLE)


def summary(result: InvoiceResult) -> str:
    """The verdict in one sentence."""
    if result.verdict is None:
        return result.error or "This message could not be checked."
    needed = sum(c.applies and c.key in {row.key for row in ROWS} for c in result.checks)
    if result.verdict is Verdict.EXTRACTABLE:
        return f"All {needed} VAT details needed for this invoice can be extracted."
    names = {
        v: ", ".join(TITLES.get(c.key, c.key) for c in open_checks(result) if c.result is v) for v in Verdict
    }
    parts = [
        f"{text}: {names[v]}"
        for v, text in (
            (Verdict.NOT_EXTRACTABLE, "missing or contradictory"),
            (Verdict.NEEDS_PERSON, "to be checked by a person"),
        )
        if names[v]
    ]
    text = "; ".join(parts)
    return f"{text[0].upper()}{text[1:]}. The law asks for {needed} VAT details in this invoice."


def invoice_name(result: InvoiceResult) -> str:
    return result.invoice.value("BT-1") or f"message {result.invoice.message_ref or '(no reference)'}"


def required_paths(result: InvoiceResult) -> set[str]:
    return {path for check in result.checks if check.applies for path in check.findings}


def in_order(findings: list[Finding]) -> list[Finding]:
    """By path, numbers as numbers; document level first."""
    def key(f: Finding):
        return f.path.startswith("BG-"), [int(n) for n in re.findall(r"\d+", f.path)]
    return sorted(findings, key=key)
