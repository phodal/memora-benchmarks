# Memora benchmarks

This repository contains the public, de-identified benchmark fixtures and
replay scripts used while developing Memora project context features.

Start with the [evaluation index](eval/README.md) or the [code search report](docs/code-search-benchmarks.md).

## Recent studies

| Area | Replays and observations |
| --- | --- |
| MCP source and session evidence | [Compare JSON and numbered responses, replay follow-ups and verify answer excerpts](docs/context-mcp-benchmark.md) |
| Mixed code and test requests | [Evidence](eval/evidence/budget/task/mixed-evidence.tsv), [navigation](eval/evidence/budget/task/mixed-navigation.tsv), [review probes](eval/evidence/budget/task/mixed-navigation-review.tsv) |
| Memory applicability | [Dependency review and replay](eval/memory-applicability/README.md), [five-project mutations](eval/memory-applicability/python-stress.tsv) |
| MCP tool discovery | [Bilingual rankings](eval/toolsearch/catalog/README.md), [English OpenCode sessions and step counts](eval/toolsearch/catalog/english.md) |

The imported [Memora](https://github.com/phodal/memora) suites come from [ea4e2b29](https://github.com/phodal/memora/commit/ea4e2b29cd3d7e1f268772a63aac38aab756e199) and the MCP catalog study from [141fda2d](https://github.com/phodal/memora/commit/141fda2d042c253bb89f2ede499bd09757be2b3e). See the [original license](MEMORA-LICENSE) for these files. Keep evaluation scripts, data, reports and benchmark-only Rust drivers here. Product code stays in Memora.

## Running the imported suites

Run offline scoring here with Python 3.11 or later.

```sh
python3 -B eval/toolsearch/catalog/test_expanded.py
python3 -B eval/toolsearch/catalog/english_report.py eval/toolsearch/catalog
```

For integration tests and commands that refer to Cargo, private Rust modules, the agent launcher or other Memora files, first prepare a separate worktree from a Memora revision **after** the extraction. The source checkout and its uncommitted changes are left alone. Use a new directory for each run.

```sh
python3 prepare.py ../memora --worktree ../memora-eval-run
cd ../memora-eval-run
cargo build --locked --bin memora
python3 -B eval/continuous/conflicts.py target/debug/memora
python3 -B eval/toolsearch/quality.py target/debug/memora
python3 -B -m unittest discover -s eval/plugins -p test_routing.py
```

[prepare.py](prepare.py) copies the tracked suites and applies [Rust test wiring](rust-harness.patch) in the disposable worktree. This restores the original relative paths, example targets and access to private test modules. Run historical commands there. Existing pre-extraction checkouts already contain the original suites. The `--ci` mode modifies a clean disposable checkout directly. Pin this repository to the commit selected by Memora CI when reproducing a build. No agent or external model call runs during preparation.

## Project context suites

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
The checked-in `navigation-repository-holdout.tsv` is the frozen replay result.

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
