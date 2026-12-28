# Benchmark status

This file records the current interpretation of the checked-in benchmark
artifacts. It separates reproducible offline measurements from claims about a
real coding agent.

## Current small Memora PR

PR [#288](https://github.com/phodal/memora/pull/288) keeps the technical-reason
intent fix and its regression test in the Memora repository. The benchmark
fixtures and replay outputs remain in this repository. Rust, Windows and macOS
CI passed for the PR.

The clean five-repository replay for that change is recorded in
`project_context/navigation-intent-filter.tsv`. It improves the frozen result
from 7/15 to 8/15 full-source Top-3 cases and from 9/15 to 10/15 location Top-3
cases. This is a focused improvement and does not satisfy the 90% navigation
gate by itself.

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

The separate `continuity-history-100` replay is stronger in execution count. It
used 100 pinned public Git transitions and launched 300 distinct loopback model
sessions, with 100 predecessor captures and two successors per timeline. The
public commits and workspace transitions are real, while the task notes remain
synthetic. This proves repeatable independent session execution, but it is not
a study of 100 naturally occurring user conversations.

## Acceptance interpretation

The current artifacts support reproducibility and failure analysis. They do
not support declaring the overall acceptance goal complete. The remaining
work is to validate natural task quality, independent decision recall, and
cross-session state restoration with paired tasks that represent real session
transitions while keeping private data and credentials out of the repository.

## Qoder handoff pilot

A paid pilot was run on December 27, 2026 using the clean PR binary at
`0c6d5dca`, Qoder CLI with `DeepSeek-Flash`, and five public repositories across
Python, Go, and JavaScript. Each repository had one full and one brief successor
run. The sanitized numeric rows are in
[`agent-continuity-qoder-2026-12-27.tsv`](project_context/agent-continuity-qoder-2026-12-27.tsv).

- 9/10 strict end-to-end rows passed.
- Recovery scored 107/110 required fields, or 97.3%.
- Full handoff mode scored 52/55, or 94.5%.
- Brief mode scored 55/55.
- One full Kleur row failed because the predecessor captured only 6/9 required
  fields. The successor still recovered 8/11 fields and found the current line.
- Qoder reported no usable input or output token totals in these rows. Tool
  bytes and provider context ratios remain separate measurements.

This is a five-repository pilot, not a 100-session study. It is stronger than the
offline preflight because an independent successor model session used the
handoff tool, but the sample is too small to establish a general end-to-end
success gate by itself.

## Qoder repeated-run cohort

On December 27, 2026, Qoder CLI with DeepSeek-Flash ran ten repetitions of
five public repository snapshots in two Memora handoff modes. This produced
100 planned predecessor-to-successor trials. The runner started 100 predecessor
sessions and 95 successor sessions, with 195 unique session IDs. Five trials
ended before a handoff could be created and remain in the scoring denominator.
The task notes and one-line changes between sessions are synthetic. This cohort
measures repeatability on five scenarios.

The [sanitized TSV](project_context/agent-continuity-qoder-100-2026-12-27.tsv)
uses Memora commit `6e0fd969dc6a7cb87de6d2dc7205fcae6f7e3233`. To reproduce the
procedure, build that revision and run the command below ten times from this
repository with a fresh output directory each time. The command spends Qoder
credits. Use Python 3.10 or later. Keep event files local.

```sh
python3 project_context/agent_continuity.py \
  --binary /path/to/memora/target/debug/memora \
  --run-paid --out /tmp/memora-qoder-cohort-01
```

| Mode | Strictly passed | Recovered fields | Successor tool-result bytes | Resume payload bytes |
| --- | ---: | ---: | ---: | ---: |
| Full handoff | 32/50 | 483/550 | 1,265,290 | 246,643 |
| Brief handoff | 36/50 | 477/550 | 616,648 | 103,262 |
| Total | 68/100 | 960/1,100 | 1,881,938 | 349,905 |

- The 87.3% overall field recovery falls below the 90% gate. The current
  source line was recovered in 89/100 trials and the validation status in
  91/100. No successor explicitly reported the old validation as current.
- Among parsed successor answers, 41 mismatches in progress, failed attempts,
  and validation contained the expected text with extra material. In 36 of
  those cases the only difference was the field label from the handoff summary.
  The strict scores above retain those failures.
- Brief mode emitted 51.3% fewer successor tool-result bytes in aggregate,
  with slightly lower field recall. The 22 cohort-and-repository pairs where
  both modes passed used 55.2% fewer successor tool-result bytes in brief mode
  (257,141 vs. 573,843). This subset is selected after scoring and is a
  diagnostic, so it cannot establish comparable-quality savings for the suite.
- All trials lack usable provider input and output token totals. This study
  compares two Memora modes. Establishing an end-to-end gain requires a
  separately paired baseline with the same built-in tools and task state.

## Structured WorkItem progress replay

Memora [PR #289](https://github.com/phodal/memora/pull/289) delivers failed
approaches and optional reasons through the existing immutable progress
section. The PR adds no repository-specific retrieval rules. Its replay uses
five pinned public repositories in four languages and synthetic predecessor
notes. The five repositories overlap with the Qoder cohort only at Click.
For each repository, the successor reads at the original commit, with a
dirty captured input, and at the pinned successor commit.

The [offline TSV](project_context/workitem-failed-approaches.tsv) records 30/30
attempt entries preserved across 15 states. The two validation source states
in each row matched the PR #288 control. The progress page ranged from 589 to
610 bytes. No agent or hosted model was involved in this replay.

```sh
python3 project_context/workitem_validation.py \
  --binary /path/to/memora/target/debug/memora \
  --fixtures /tmp/workitem-fixtures --fetch --failed-approaches
```

## Navigation with a fixed response budget

The [offline replay](project_context/navigation-equal-budget-pr288.tsv) uses
the frozen navigation repository holdout and the PR #288 binary at
`6e0fd969`. Both modes now have the same 4 KiB cap.

| Mode | Top-3 | Response bytes |
| --- | ---: | ---: |
| Full source | 8/15 | 60,687 |
| Source locations | 11/15 | 58,519 |

Three of the four location misses were returned beyond rank 3. The remaining
miss was present in the planned ranges but removed during budget selection.
Increasing the location cap from 2 to 4 KiB recovered one Top-3 case. The
combination of higher coverage and 3.6% fewer tool-result bytes at the same
cap remains below both acceptance thresholds.

```sh
python3 project_context/navigation_structural.py \
  --binary /path/to/memora/target/debug/memora \
  --manifest project_context/navigation-repository-holdout.json \
  --full-cap 4096 --location-cap 4096 --diagnose-tests --trace
```

### Reordering the same ranges

The [ordering replay](project_context/navigation-order-pr288.tsv) scores 36
queries in both formats at 4 KiB, using the same PR #288 binary. For each
response, the selected source intervals and their contents stay fixed. The
replay changes only their order. Verification byte counts from the baseline
are outside this comparison.

| Suite | Full Top-3 | Locations Top-3 |
| --- | ---: | ---: |
| Structural development | 9/15 | 11/15 |
| Repository holdout replay | 8/15 | 11/15 |
| Go and TypeScript validation | 4/6 | 5/6 |

The baseline matched planner priority for every labeled target. Giving
definitions priority or fusing their ranks with the original order recovered
no new Top-3 results. Prioritizing the first range per file lost one Top-3
result in each format on development and recovered none. Keep the existing
order.

Of the nine location misses, eight reached the response below rank three,
including five test mapping queries. One target was lost during packing.
Full source had 13 misses at packing and two after it. Start with the test
candidate scorer and distinguish direct evidence in the test from shared
suite vocabulary. Earlier whole-test lexical ranking and body-only rank
fusion did not generalize.

```sh
for suite in structural-cases repository-holdout adr-repositories-validation; do
  python3 project_context/navigation_structural.py \
    --binary /path/to/memora/target/debug/memora \
    --manifest "project_context/navigation-$suite.json" \
    --full-cap 4096 --location-cap 4096 --diagnose-order
done
```

For project knowledge, measure supported current decisions and explicitly
retired clauses separately from document retrieval. For continuity, compare
the structured WorkItem payload with an equivalent baseline carrying the same
predecessor facts, using a separate successor session and the same built-in
tools in each arm.
