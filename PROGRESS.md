# Progress
**Now:** M0 (gate).
**Done:** contracts and specs; M0-1 official rules, M0-2 parser and M0-3 mapping (all reviewed); inventory of all terms (docs/TERMS_COVERAGE.csv).
**In progress:** acceptance tests for M1-01 to M1-10 (tests only), M0-4 verdict and reports (first review rejected it; fixes being built; tests/acceptance/test_verdict_unsafe.py is red until then).
**Next three:** merge and review M0-4, close M0, M1-01.
Worktree branches wt/* hold unmerged work and are local only.

## Run
    scripts/fetch_vendor.sh
    uv venv .venv && uv pip install -e '.[dev]'
    .venv/bin/python -m pytest -n 4

## Resume
Read this file, backlog.json and DECISIONS.md, run the tests, continue with the first open unit.
