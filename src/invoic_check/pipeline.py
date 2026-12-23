"""One file in, one result per message out: parse, map, legal checks, verdict, then UBL and the official rules.

The verdict is settled before the official rules run. A failure there is reported, and changes nothing else.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .edifact.tree import Message, parse
from .legal import TITLES, legal_checks
from .model import Finding, LegalCheck, MappedInvoice, RuleHit, Status, Verdict
from .rules import RulesError, check_ubl
from .verdict import decide

SPECIFICATION = "urn:cen.eu:en16931:2017"  # BT-24: says which standard the output follows


@dataclass
class InvoiceResult:
    verdict: Verdict | None         # None: this message could not be checked, see error
    checks: list[LegalCheck]
    invoice: MappedInvoice
    rule_hits: list[RuleHit] = field(default_factory=list)
    rules_error: str | None = None  # set: the official rules did not run, so no hits means nothing
    ubl: bytes | None = None
    error: str | None = None


def check_file(source: str | Path | bytes) -> list[InvoiceResult]:
    """Raises OSError or EdifactError if the file cannot be read as EDIFACT at all."""
    data = source if isinstance(source, bytes) else Path(source).read_bytes()
    return [_check(message) for message in parse(data)]


def _check(message: Message) -> InvoiceResult:
    problems = [str(p) for p in message.problems]
    empty = MappedInvoice(message.ref, message.directory, warnings=problems)
    if message.type != "INVOIC":
        return InvoiceResult(None, [], empty, error=f"This message is of type {message.type or '(none)'}, not INVOIC.")
    try:
        from .mapping.engine import map_message
        invoice = map_message(message)
        invoice.warnings = list(dict.fromkeys([*problems, *map(str, invoice.warnings)]))
        checks = legal_checks(invoice)
        verdict = decide(checks)
        _add_missing(invoice, checks)
        _add_specification(invoice)
    except LookupError as exc:
        text = f"The tool cannot map directory {message.directory or '(none)'} ({_say(exc)})."
        return InvoiceResult(None, [], empty, error=text)
    except Exception as exc:  # one broken message must not hide the other invoices of the file
        return InvoiceResult(None, [], empty, error=f"The message could not be checked: {_say(exc)}")
    result = InvoiceResult(verdict, checks, invoice)
    try:
        from .ubl import to_ubl
        result.ubl = to_ubl(invoice)
        result.rule_hits = check_ubl(result.ubl)
    except RulesError as exc:
        result.rules_error = str(exc)
    except Exception as exc:  # reported below, never a reason to lose the verdict
        what = "the UBL invoice could not be written" if result.ubl is None else "the official rules failed"
        result.rules_error = f"{what}: {_say(exc)}"
    return result


def _say(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def _add_missing(invoice: MappedInvoice, checks: list[LegalCheck]) -> None:
    """A detail that a check looked for and did not find gets its own line in the reports."""
    known = {f.path for f in invoice.findings}
    for check in checks:
        for path in check.findings:
            if path not in known:
                known.add(path)
                invoice.findings.append(Finding(path.rsplit("/", 1)[-1].split("[")[0], path, Status.MISSING,
                                                note=f"Not found in the file. Looked for: {TITLES[check.key]}."))


def _add_specification(invoice: MappedInvoice) -> None:
    old = invoice.at("BG-2/BT-24")
    if old and old.status not in (Status.MISSING, Status.NOT_APPLICABLE):
        return
    if old:
        invoice.findings.remove(old)
    invoice.findings.append(Finding("BT-24", "BG-2/BT-24", Status.DIFFERENT_FORM, SPECIFICATION, added_by_tool=True,
                                    note="added by tool: technical constant, not taken from the file"))
