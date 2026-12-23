# Progress
**Now:** M1 and M2 for D.01B.
**Done:** M0, all four units reviewed and approved: official rules, parser, mapping compared with the UBL twins, verdict and reports. Inventory of all terms (docs/TERMS_COVERAGE.csv).
**In progress:** M0-6 and M1-01 to M1-05 are merged and green, their review is running. M0-5 (surviving mutants of the verdict code), mapping for M1-06 to M1-10 (tests written), acceptance tests for M1-11 to M1-15.
**Next three:** finish the reviews of M0-6 and M1-01 to M1-05, merge M1-06 to M1-10, build M1-11 to M1-15.
Worktree branches wt/* hold unmerged work and are local only.

## Run
    scripts/fetch_vendor.sh
    uv venv .venv && uv pip install -e '.[dev]'
    .venv/bin/python -m pytest -n 4

## Resume
Read this file, backlog.json and DECISIONS.md, run the tests, continue with the first open unit.
