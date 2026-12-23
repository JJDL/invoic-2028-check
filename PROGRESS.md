# Progress
**Now:** M1 and M2 for D.01B.
**Done:** M0, all four units reviewed and approved: official rules, parser, mapping compared with the UBL twins, verdict and reports. Inventory of all terms (docs/TERMS_COVERAGE.csv).
**In progress:** M0-6 and M1-01 to M1-05: mapping approved; the verdict part was rejected once and fixed, second review to come. Two tests are red here until the next merge (test_verdict_followups2.py: dated DTM 432, unknown currency); their fix is on wt/m06. M1-06 to M1-10: mapping done on wt/m06, review running. M1-11 to M1-15 being built. Tests for M1-16 to M1-20. M0-5 (surviving mutants). M5-1 (second parser).
**Next three:** merge M1-06 to M1-10, second review of M0-6, D.96A units.
Worktree branches wt/* hold unmerged work and are local only.

## Run
    scripts/fetch_vendor.sh
    uv venv .venv && uv pip install -e '.[dev]'
    .venv/bin/python -m pytest -n 4

## Resume
Read this file, backlog.json and DECISIONS.md, run the tests, continue with the first open unit.
