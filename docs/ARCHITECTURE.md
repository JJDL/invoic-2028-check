# Architecture and contracts

Pipeline: `bytes -> lexer -> directory + tree -> mapper -> findings -> (UBL -> official rules) and (legal -> verdict) -> reports`.
Types are in `src/invoic_check/model.py`. Do not change them without the lead's agreement.

## Contracts

| Module | Public API |
|---|---|
| `edifact/lexer.py` | `lex(data: bytes) -> Interchange`. `Interchange(una, charset, segments)`, `RawSegment(index, offset, tag, elements: list[list[str]])`, `EdifactError(message, offset)` |
| `edifact/directory.py` | `load_directory("D01B") -> Directory` from `vendor/edifact-mapping` (cached). Knows each segment's element layout and the INVOIC group structure. Corrections to known faults in that source are listed in one place with the reason |
| `edifact/tree.py` | `parse(data: bytes) -> list[Message]`, one per UNH. `Message(ref, directory, association, root: Group, problems)`; `Group(name, index, path, segments, groups)`; `Segment.get("C507/2380", n=1) -> str or None`; `Segment.source("C507/2380", n=1) -> Source`; `Group.segs("DTM")`, `Group.subs("SG2")` |
| `rules.py` | `check_ubl(xml: bytes) -> list[RuleHit]`: the official XSLT, unmodified. Raises if the stylesheet fired no rule at all |
| `terms.py` | `TERMS: dict[str, Term]` from `data/terms.yaml`; each entry has id, name, group, cardinality if known, and its source |
| `mapping/engine.py` | `map_message(msg: Message) -> MappedInvoice`, looking elements up by data element number so that one rule can serve several directories |
| `ubl.py` | `to_ubl(inv: MappedInvoice) -> bytes`; writes only findings that have a target. It never fills a gap |
| `legal.py` / `verdict.py` | `legal_checks(inv) -> list[LegalCheck]`; `decide(checks) -> Verdict` |
| `pipeline.py` | `check_file(path or bytes) -> list[InvoiceResult]` |
| `cli.py` | `invoic-check FILE... --out DIR` writes JSON, HTML and CSV |

## Rules for everyone

- Amounts, prices, quantities and rates are `Decimal` or the original string. Never `float`.
- A status other than one_to_one needs a `note` a non-programmer understands.
- one_to_one: target equals raw. different_form: same content, other notation (date format, decimal mark, translated code, joined text).
- missing, conflicting, ambiguous and free_text_only have `target=None`. No guesses and no defaults.
- EDIFACT repeats: two sources with equal content give one finding with two sources; different content is conflicting, unless the term may repeat.
- An unknown qualifier is never dropped silently: it goes into `MappedInvoice.warnings` with its position.
- Third-party data is read from `vendor/` at run time (`paths.vendor_dir()`). In a worktree set `INVOIC_VENDOR=/home/user/invoic-2028-check/vendor` and use `/home/user/invoic-2028-check/.venv/bin/python`.
- Tests that need a source file skip nothing: a missing vendor directory is a failure.
- No real companies in our own files, except inside the official samples, which stay in `vendor/`.
