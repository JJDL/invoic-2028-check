"""Shared result types. Every stage reads or writes these; see docs/ARCHITECTURE.md."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Status(StrEnum):
    ONE_TO_ONE = "one_to_one"          # target text equals the raw text
    DIFFERENT_FORM = "different_form"  # same content, other representation
    MISSING = "missing"
    CONFLICTING = "conflicting"        # sources disagree; target stays None
    FREE_TEXT_ONLY = "free_text_only"  # only found in uncoded text; target stays None
    AMBIGUOUS = "ambiguous"            # several readings; target stays None
    NOT_APPLICABLE = "not_applicable"


PASSING = frozenset({Status.ONE_TO_ONE, Status.DIFFERENT_FORM, Status.NOT_APPLICABLE})


class Verdict(StrEnum):
    EXTRACTABLE = "extractable"
    NOT_EXTRACTABLE = "not_extractable"
    NEEDS_PERSON = "needs_person"


@dataclass(frozen=True)
class Source:
    """One raw value and exactly where it stood in the file."""
    segment: int     # 1-based position in the interchange, UNA not counted
    tag: str         # "NAD"
    group: str       # "SG2[1]" or "SG26[3]/SG29[1]"; "" at message level
    element: str     # "C080/3036#1" (composite/element#occurrence) or "1082"
    raw: str         # text after release characters are resolved, otherwise untouched
    offset: int = 0  # byte offset of the segment in the file


@dataclass
class Finding:
    """What happened to one business term in one place of the invoice."""
    term: str                       # "BT-131"
    path: str                       # "BG-25[3]/BT-131"; repeatable terms carry an index: "BT-29[1]"
    status: Status
    target: str | None = None       # EN 16931 value: ISO date, plain decimal, or text
    sources: list[Source] = field(default_factory=list)
    attrs: dict[str, str] = field(default_factory=dict)  # scheme, unit, currency, mime, filename
    note: str = ""                  # plain-English reason, required unless one_to_one
    added_by_tool: bool = False     # technical constant such as BT-24, never a VAT detail


@dataclass
class MappedInvoice:
    message_ref: str                # UNH 0062
    directory: str                  # "D01B"
    findings: list[Finding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def at(self, path: str) -> Finding | None:
        return next((f for f in self.findings if f.path == path), None)

    def value(self, path: str) -> str | None:
        f = self.at(path)
        return f.target if f else None

    def all(self, term: str) -> list[Finding]:
        return [f for f in self.findings if f.term == term]

    def indexes(self, group: str) -> list[int]:
        """Occurrence numbers of a group, e.g. indexes('BG-25') -> [1, 2, 3]."""
        prefix = group + "["
        found = {int(f.path[len(prefix):].split("]")[0]) for f in self.findings if f.path.startswith(prefix)}
        return sorted(found)


@dataclass(frozen=True)
class RuleHit:
    rule: str        # "BR-CO-16"
    severity: str    # "fatal" or "warning"
    location: str
    text: str


@dataclass(frozen=True)
class LegalCheck:
    """One VAT detail required (or not) for this invoice, and what the findings say about it."""
    key: str             # "issue_date"
    law: str             # "§ 14 Abs. 4 Satz 1 Nr. 3 UStG"
    applies: bool
    result: Verdict      # contribution of this detail to the invoice verdict
    findings: tuple[str, ...]  # paths relied on
    reason: str
