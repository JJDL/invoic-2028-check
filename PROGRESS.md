# Progress
**Now:** M1 and M2 for D.01B.
**Done:** M0, all four units reviewed and approved: official rules, parser, mapping compared with the UBL twins, verdict and reports. Inventory of all terms (docs/TERMS_COVERAGE.csv).
**In progress:** M0-5 (surviving mutants of the verdict code), M0-6 (review follow-ups, rulings 81 to 86), M1-01 to M1-05 (tests written, features being built), acceptance tests for M1-06 to M1-10.
**Next three:** review and merge M0-6, review and merge M1-01 to M1-05, build M1-06 to M1-10.
Worktree branches wt/* hold unmerged work and are local only.

## Run
    scripts/fetch_vendor.sh
    uv venv .venv && uv pip install -e '.[dev]'
    .venv/bin/python -m pytest -n 4

## Resume
Read this file, backlog.json and DECISIONS.md, run the tests, continue with the first open unit.
