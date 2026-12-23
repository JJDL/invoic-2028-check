"""Every name in terms.yaml has to stand in the cited vendor file, next to the identifier it is given to."""
import re
from pathlib import Path

import pytest

from invoic_check.paths import vendor_dir
from invoic_check.terms import GROUPS, TERMS, UNCONFIRMED, path_pattern

ALL = {**GROUPS, **TERMS}


def test_every_identifier_is_there_once():
    assert list(TERMS) == [f"BT-{n}" for n in range(1, 166)]
    assert list(GROUPS) == [f"BG-{n}" for n in range(1, 33)]
    assert all(t.group in GROUPS for t in ALL.values() if t.group)


@pytest.mark.parametrize("term", ALL.values(), ids=lambda t: t.id)
def test_the_source_says_it(term):
    if term.source is None:
        assert term.name is None and term.described_as is None
        return
    file, line = term.source.rsplit(":", 1)
    root = Path(__file__).resolve().parents[2] if file.startswith("docs/") else vendor_dir()
    lines = (root / file).read_text("utf-8").splitlines()[int(line) - 1:]
    assert re.search(rf"\b{term.id}\b", lines[0])
    if term.name:
        assert term.name.lower() in lines[0].lower()
    else:
        shown = term.described_as if term.described_as.startswith("[") else term.described_as.split("/")[-1]
        assert shown in " ".join(lines[:4])


def test_unconfirmed_lists_exactly_the_terms_without_a_name():
    assert sorted(UNCONFIRMED) == sorted(t.id for t in ALL.values() if t.name is None)


def test_labels_fall_back_to_what_the_example_shows():
    assert TERMS["BT-1"].label == "Invoice number"
    assert TERMS["BT-35"].label == "Seller address line 1"
    assert TERMS["BT-4"].label == "BT-4"


def test_path_pattern():
    assert path_pattern("BT-1") == "BT-1"
    assert path_pattern("BT-160") == "BG-25[]/BG-31/BG-32[]/BT-160"
    assert path_pattern("BT-29") == "BG-4/BT-29[]"
