"""The EN 16931 business terms and groups, with the file that confirms each name (data/terms.yaml)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources

import yaml


@dataclass(frozen=True)
class Term:
    """A business term (BT) or a business group (BG); for a group, `group` is the group around it."""
    id: str
    name: str | None            # None: no source file states the name, see UNCONFIRMED
    group: str | None           # "BG-25"; None at invoice level
    repeatable: bool            # may occur more than once within its group
    source: str | None          # "file:line" below vendor/, or in docs/
    described_as: str | None = None  # what an official example shows for it, only where the name is None

    @property
    def label(self) -> str:
        """Text for reports: the confirmed name, else what the official example shows, else the id."""
        return self.name or self.described_as or self.id


def _load() -> tuple[dict[str, Term], dict[str, Term], tuple[str, ...]]:
    data = yaml.safe_load(resources.files(__package__).joinpath("data/terms.yaml").read_text("utf-8"))
    groups, terms = ({entry["id"]: Term(**entry) for entry in data[kind]} for kind in ("groups", "terms"))
    return groups, terms, tuple(data["unconfirmed"])


GROUPS, TERMS, UNCONFIRMED = _load()


def path_pattern(term_id: str) -> str:
    """The full path with [] for every index: "BT-160" -> "BG-25[]/BG-31/BG-32[]/BT-160"."""
    term: Term | None = TERMS.get(term_id) or GROUPS[term_id]
    steps: list[str] = []
    while term:
        steps.insert(0, term.id + ("[]" if term.repeatable else ""))
        term = GROUPS[term.group] if term.group else None
    return "/".join(steps)


def pattern_of(path: str) -> str:
    """Drop the numbers from the indexes of a finding's path, so that it compares with path_pattern()."""
    return re.sub(r"\[[1-9][0-9]*\]", "[]", path)
