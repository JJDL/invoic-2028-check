import pytest

from invoic_check.model import LegalCheck, Verdict
from invoic_check.verdict import decide

E, N, P = Verdict.EXTRACTABLE, Verdict.NOT_EXTRACTABLE, Verdict.NEEDS_PERSON


@pytest.mark.parametrize(
    "results,expected",
    [
        ([E], E),
        ([P], P),
        ([N], N),
        ([E, P], P),
        ([P, E], P),
        ([P, N], N),
        ([N, P], N),
        ([E, N, E], N),
        ([E, E], E),
    ],
)
def test_the_worst_wins(results, expected):
    assert decide([LegalCheck("k", "l", True, r, (), "r") for r in results]) is expected


def test_no_checks_needs_a_person():
    assert decide([]) is Verdict.NEEDS_PERSON  # ruling 41
