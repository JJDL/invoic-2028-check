"""One file in, one result per message out: parse, map, legal checks, verdict, UBL, official rules.

The verdict is settled before the official rules run. A failure there is reported, and changes nothing else.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .edifact.tree import Message, parse
from .legal import TITLES, legal_checks
from .mapping.engine import map_message
from .model import Finding, LegalCheck, MappedInvoice, RuleHit, Status, Verdict
from .rules import RulesError, check_ubl
from .terms import TERMS, path_pattern
from .ubl import to_ubl
from .verdict import decide

SPECIFICATION = "urn:cen.eu:en16931:2017"  # BT-24: says which standard the output follows
OPTIONAL_NOTE = "not in the file; not required for this invoice"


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
    if message.type != "INVOIC":
        return _unchecked(message, f"This message is of type {message.type or '(none)'}, not INVOIC.")
    if any(p.code == "unknown_directory" for p in message.problems):
        return _unchecked(message, f"The tool does not know directory {message.directory or '(none)'}.")
    invoice = None
    try:
        invoice = map_message(message)
        invoice.warnings = list(dict.fromkeys([*problems, *map(str, invoice.warnings)]))
        checks = legal_checks(invoice)
        verdict = decide(checks)
        _settle_absent(invoice, checks)
        _add_specification(invoice)
    except Exception as exc:  # one broken message must not hide the other invoices of the file
        if invoice is None and isinstance(exc, LookupError):
            return _unchecked(
                message, f"The tool cannot map directory {message.directory or '(none)'} ({_say(exc)})."
            )
        return _unchecked(message, f"The message could not be checked: {_say(exc)}")
    result = InvoiceResult(verdict, checks, invoice)
    try:
        result.ubl = to_ubl(invoice)
        result.rule_hits = check_ubl(result.ubl)
    except RulesError as exc:
        result.rules_error = str(exc)
    except Exception as exc:  # reported below, never a reason to lose the verdict
        what = "the UBL invoice could not be written" if result.ubl is None else "the official rules failed"
        result.rules_error = f"{what}: {_say(exc)}"
    return result


def _unchecked(message: Message, error: str) -> InvoiceResult:
    invoice = MappedInvoice(message.ref, message.directory, warnings=[str(p) for p in message.problems])
    return InvoiceResult(
        None, [], invoice, rules_error="not run, because the message was not checked", error=error
    )


def _say(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def _settle_absent(invoice: MappedInvoice, checks: list[LegalCheck]) -> None:
    """Ruling 30: "missing" is for details the law requires here, "not_applicable" for other absent terms."""
    wanted = {
        path: TITLES[check.key] for check in reversed(checks) if check.applies for path in check.findings
    }
    for f in invoice.findings:
        title = wanted.pop(f.path, None)
        if f.target is None and not f.sources and f.status in (Status.MISSING, Status.NOT_APPLICABLE):
            _absent(f, title)
    known = {f.term for f in invoice.findings}
    paths = [path_pattern(term).replace("[]", "[1]") for term, entry in TERMS.items()
             if term not in known and (entry.name or entry.described_as)]  # no source file knows BT-4
    for path in [*wanted, *(p for p in paths if _term(p) not in {_term(w) for w in wanted})]:
        invoice.findings.append(_absent(Finding(_term(path), path, Status.MISSING), wanted.get(path)))


def _absent(finding: Finding, title: str | None) -> Finding:
    finding.status = Status.MISSING if title else Status.NOT_APPLICABLE
    searched = finding.note if finding.note and finding.note != OPTIONAL_NOTE else "not in the file"
    finding.note = f"{searched}; needed for: {title}" if title else OPTIONAL_NOTE
    return finding


def _term(path: str) -> str:
    return path.rsplit("/", 1)[-1].split("[")[0]


def _add_specification(invoice: MappedInvoice) -> None:
    old = invoice.at("BG-2/BT-24")
    if old and old.status not in (Status.MISSING, Status.NOT_APPLICABLE) and not old.added_by_tool:
        return
    if old:
        invoice.findings.remove(old)
    invoice.findings.append(
        Finding(
            "BT-24",
            "BG-2/BT-24",
            Status.NOT_APPLICABLE,
            SPECIFICATION,
            added_by_tool=True,
            note="added by tool: technical constant, not taken from the file",
        )
    )
