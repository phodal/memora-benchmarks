# Benchmark status

This file records the current interpretation of the checked-in benchmark
artifacts. It separates reproducible offline measurements from claims about a
real coding agent.

## Memora PR replay

The clean replay below uses the Memora PR branch at commit `0c6d5dca` and the
frozen five-repository, three-language navigation manifest.

```sh
python3 project_context/navigation_structural.py \
  --binary /path/to/memora/target/debug/memora \
  --manifest project_context/navigation-repository-holdout.json \
  --diagnose-tests --trace
```

The replay produced 15 cases and 30 mode rows.

| Delivery mode | Top-3 | Any rank | Response bytes |
| --- | ---: | ---: | ---: |
| Full source, 4 KiB cap | 7/15 | 9/15 | 60,660 |
| Locations, 2 KiB cap | 9/15 | 12/15 | 28,913 |

The compact response uses 52.4% fewer `code.task` payload bytes in this run.
The quality target is not met by this clean PR replay. A result from a dirty
working tree must not be reported as a PR result.

## Project knowledge

The repository holdout reports 15/16 relevant decision sources at the compact
8 KiB or untruncated setting, and 11/16 at the compact 5 KiB setting. These are
source-recall measurements over synthetic or replayed decision fixtures. They
do not measure whether a model selected the right decision in a natural task or
whether the decision was sufficient to complete the task.

## Cross-session memory

`session_pairs/runs.tsv` contains 100 paired A/B runs, but the scenarios are
anonymous synthetic Python chains. They are not 100 replays of natural private
sessions.

| Arm | Passed | Correct | Tool-result bytes | Memora bytes |
| --- | ---: | ---: | ---: | ---: |
| A, built-in retrieval | 89/100 | 90/100 | 172,317 | 0 |
| B, context-only Memora | 91/100 | 91/100 | 294,671 | 197,062 |

The Memora arm used 71.0% more tool-result bytes in this cohort. The run does
not establish token savings, because the published rows do not contain a
provider tokenizer count for the full prompt history. The `ratio` fields are
provider-reported context ratios and are not token totals.

`first_complete` is a fixture-level check that the first `code.task` response
contained the expected chain definitions. It is not a critical task-state
recovery score. The checked-in artifacts therefore do not demonstrate the 90%
critical task-state recovery gate.

## Acceptance interpretation

The current artifacts support reproducibility and failure analysis. They do
not support declaring the overall acceptance goal complete. The remaining
work is to validate natural task quality, independent decision recall, and
cross-session state restoration with paired tasks that represent real session
transitions while keeping private data and credentials out of the repository.
