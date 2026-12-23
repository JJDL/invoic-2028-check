# Progress
**Now:** M0 (gate). **Done:** contracts, agents, sources fetched.
**In progress:** M0-1 rules runner, M0-2 parser. **Next three:** M0-3 twin comparison, M0-4 D.01B end to end, M1 backlog.

## Run
    scripts/fetch_vendor.sh
    uv venv .venv && uv pip install -e '.[dev]'
    .venv/bin/python -m pytest

## Resume
Read this file, backlog.json and DECISIONS.md, run the tests, continue with the first open unit.
