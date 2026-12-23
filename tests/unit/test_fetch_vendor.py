"""Offline checks of the fetch script; the real download is run by hand into a scratch directory."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "fetch_vendor.sh"


def test_pins_match_licences():
    pins = set(re.findall(r"(\S+/\S+)\s+([0-9a-f]{40})", SCRIPT.read_text()))
    listed = set(re.findall(r"\| (\S+/\S+) \| ([0-9a-f]{40}) \|", (ROOT / "LICENSES.md").read_text()))
    assert len(pins) == 4
    assert pins == listed


def test_refuses_a_directory_that_is_not_a_checkout(tmp_path):
    (tmp_path / "en16931").mkdir()
    (tmp_path / "en16931" / "stray.txt").write_text("x")
    run = subprocess.run([SCRIPT, tmp_path], capture_output=True, text=True)
    assert run.returncode != 0
    assert "not a git checkout" in run.stderr
