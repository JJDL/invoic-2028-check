"""invoic-check FILE... --out DIR: one JSON, HTML and CSV report per file, one line per invoice on stdout."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .edifact.lexer import EdifactError
from .pipeline import check_file
from .report import csv_matrix, html_report, json_report, summary
from .report.common import VERDICTS, invoice_name


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="invoic-check",
        description=(
            "Can every VAT detail of an EDIFACT INVOIC "
            "be extracted into EN 16931? Technical evidence, not tax advice."
        ),
    )
    parser.add_argument("files", nargs="+", type=Path, metavar="FILE")
    parser.add_argument("--out", required=True, type=Path, metavar="DIR", help="folder for the reports")
    args = parser.parse_args(argv)
    try:
        args.out.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        parser.error(f"cannot use {args.out}: {exc.strerror}")
    incomplete = False
    for file, name in zip(args.files, _report_names(args.files), strict=True):
        try:
            results = check_file(file)
        except (OSError, EdifactError) as exc:
            print(f"{_line(file)}: could not be read: {_line(exc)}", file=sys.stderr)
            incomplete = True
            continue
        reports = {"json": json_report(results, file.name), "html": html_report(results, file.name),
                   "csv": csv_matrix(results)}
        for ending, text in reports.items():
            (args.out / f"{name}.{ending}").write_text(text, encoding="utf-8", errors="replace", newline="")
        if all(r.verdict is None for r in results):   # ruling 31: no invoice we can check
            incomplete = True
        for r in results:
            print(f"{_line(file)}: {_line(invoice_name(r))}: {VERDICTS[r.verdict]}. {_line(summary(r))}")
    return 2 if incomplete else 0


def _report_names(files: list[Path]) -> list[str]:
    """The input name without its ending; a repeated one gets a number, so nothing is overwritten."""
    taken = set()
    names = []
    for file in files:
        name, n = file.stem, 1
        while name.lower() in taken or n > 1 and name.lower() in {f.stem.lower() for f in files}:
            n += 1
            name = f"{file.stem}-{n}"
        taken.add(name.lower())
        names.append(name)
    return names


def _line(value: object) -> str:
    """Values come from the file: nothing in them may start a new line or control the terminal."""
    return "".join(c if c.isprintable() else " " for c in str(value))


if __name__ == "__main__":
    sys.exit(main())
