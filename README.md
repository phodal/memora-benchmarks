# Memora benchmarks

This repository contains the public, de-identified benchmark fixtures and
replay scripts used while developing Memora project context features.

The benchmark suites cover three areas.

- `project_context/` contains code-navigation, project-knowledge, work-item,
  lifecycle, and cross-session replay data. The frozen JSON manifests and TSV
  result files are the source of truth for offline comparisons.
- `session_pairs/` contains the anonymous paired retrieval scenarios and the
  numeric results from the 100-session study. It does not contain private
  session logs, prompts, source files, or model traces.
- `context_budget/` contains the small MCP replay support module needed by the
  project-context scripts.

## Reproducing navigation results

Run from a Memora checkout after building `target/debug/memora`.

```sh
python3 /path/to/memora-benchmarks/project_context/navigation_structural.py \
  --binary /path/to/memora/target/debug/memora \
  --manifest /path/to/memora-benchmarks/project_context/navigation-repository-holdout.json \
  --diagnose-tests --trace
```

The script checks source locations against pinned public repository revisions.
It may clone those revisions when no local fixture directory is supplied. Use
`--fixtures` for an existing local fixture cache. The run emits TSV to stdout.
The checked-in `navigation-repository-holdout.tsv` is the earlier baseline and
`navigation-repository-holdout-after.tsv` records the current parser fix.

## Reproducing session-pair projections

The session-pair scripts operate on already anonymized inputs. The online
runner can consume account quota and is intentionally not required for the
offline projections.

```sh
python3 session_pairs/projection.py <private-run-directory>
python3 session_pairs/score.py <private-run-directory>
```

Do not add raw rollout files, credentials, private repository checkouts, or
unredacted model output to this repository.

## Interpretation

These artifacts measure retrieval, evidence grounding, response size, and
budget behavior. They do not by themselves establish end-to-end agent quality
or prove that a host model will avoid independent source reads.
