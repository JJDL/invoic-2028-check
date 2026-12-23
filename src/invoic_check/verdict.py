"""From the legal checks to one verdict. Official rule results never come in here."""
from __future__ import annotations

from collections.abc import Sequence

from .model import LegalCheck, Verdict


def decide(checks: Sequence[LegalCheck]) -> Verdict:
    """The worst result wins: not_extractable, then needs_person, then extractable."""
    if not checks:
        raise ValueError("no legal checks: a verdict without evidence is not possible")
    results = {check.result for check in checks}
    if Verdict.NOT_EXTRACTABLE in results:
        return Verdict.NOT_EXTRACTABLE
    if Verdict.NEEDS_PERSON in results:
        return Verdict.NEEDS_PERSON
    return Verdict.EXTRACTABLE
