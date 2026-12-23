# Progress
**Now:** M0 (gate).
**Done:** contracts and specs; M0-1 official rules (reviewed).
**In progress:** M0-2 parser (several interchanges, then review), M0-3 mapping engine and UBL writer, M0-4 verdict, reports, CLI.
**Next three:** M0-3 merge and review, M0-4 merge and review, M1 backlog.
Worktree branches wt/* hold unmerged work and are local only.

## Run
    scripts/fetch_vendor.sh
    uv venv .venv && uv pip install -e '.[dev]'
    .venv/bin/python -m pytest -n 4

## Resume
Read this file, backlog.json and DECISIONS.md, run the tests, continue with the first open unit.
