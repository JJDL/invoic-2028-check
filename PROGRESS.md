# Progress
**Now:** M0 (gate).
**Done:** contracts and specs; M0-1 official rules (reviewed).
**In progress:** M0-2 parser (first review rejected it; faults being fixed, new acceptance tests in test_m0_parser.py are red until then), M0-3 mapping and UBL (eight of nine official samples match; in review), M0-4 verdict, reports, CLI (being finished), inventory of all terms for M1.
**Next three:** merge and review M0-2, merge and review M0-4, M1 backlog.
Worktree branches wt/* hold unmerged work and are local only.

## Run
    scripts/fetch_vendor.sh
    uv venv .venv && uv pip install -e '.[dev]'
    .venv/bin/python -m pytest -n 4

## Resume
Read this file, backlog.json and DECISIONS.md, run the tests, continue with the first open unit.
