"""Aggregate fixed denominators, paired gains/losses, timing and cluster bootstrap."""

import csv
import math
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from replay import ARMS, HERE, POSTHOC, check


def save(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=rows[0].keys(), delimiter="\t", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)


def passed(row):
    return set(row["hits"]) == {"1"} if row["hits"] else int(row["ranges"]) == 0


def percentile(numbers, p):
    return sorted(numbers)[math.ceil(p * len(numbers)) - 1]


def interval(rows):
    # Resample original questions; language variants stay together.
    grouped = defaultdict(list)
    for key, delta in rows:
        grouped[key[:-2]].append(delta)
    values = [statistics.mean(items) for items in grouped.values()]
    rng = random.Random(285)
    changes = sorted(
        sum(rng.choices(values, k=len(values))) * 100 / len(values) for _ in range(5000)
    )
    return round(changes[124], 2), round(changes[4874], 2)


def summarize(folder):
    summaries = []
    comparisons = []
    for suite, n in [("frozen", 684), ("fresh", 160)]:
        arms = {}
        for arm in ARMS | POSTHOC:
            if arm in POSTHOC and not (folder / f"{suite}-{arm}.tsv").exists():
                continue
            rows = check.read(folder / f"{suite}-{arm}.tsv")
            assert len(rows) == n
            index = {(r["variant"], r["key"]): r for r in rows}
            assert len(index) == n
            arms[arm] = index
            assert index.keys() == arms["base"].keys()
            for (variant, key), row in index.items():
                assert int(row["tokens"]) <= int(variant.split("-")[-1])
                assert int(row["bytes"]) <= 65536
                base = arms["base"][variant, key]
                if arm != "base":
                    comparisons.append(
                        {
                            "suite": suite,
                            "budget": variant,
                            "key": key,
                            "base": base["hits"],
                            "arm": arm,
                            "after": row["hits"],
                            "stages_before": base["stages"],
                            "stages_after": row["stages"],
                            "ranges_before": base["ranges"],
                            "ranges_after": row["ranges"],
                            "change": int(passed(row)) - int(passed(base)),
                        }
                    )
            for variant in sorted({r["variant"] for r in rows}):
                block = [r for r in rows if r["variant"] == variant]
                primary = [
                    r
                    for r in block
                    if r["hits"] and (suite == "fresh" or r["repo"] == "ignore")
                ]
                negatives = [r for r in block if not r["hits"]]
                positives = [r for r in block if r["hits"]]
                sets = {
                    "en": [r for r in primary if r["key"].endswith("en")],
                    "zh": [r for r in primary if r["key"].endswith("zh")],
                    "cross": [r for r in primary if r["cross"] == "1"],
                    "primary": primary,
                    "negative": negatives,
                    "all_positive": positives,
                }
                for name, group in sets.items():
                    deltas = [
                        (
                            r["key"],
                            int(passed(r))
                            - int(passed(arms["base"][variant, r["key"]])),
                        )
                        for r in group
                    ]
                    low, high = interval(deltas) if arm != "base" else (0, 0)
                    times = [float(r["ms"]) for r in group]
                    summaries.append(
                        {
                            "suite": suite,
                            "arm": arm,
                            "budget": variant,
                            "group": name,
                            "n": len(group),
                            "complete_or_empty": sum(map(passed, group)),
                            "gain": sum(d > 0 for _, d in deltas),
                            "loss": sum(d < 0 for _, d in deltas),
                            "ci_low_pp": low,
                            "ci_high_pp": high,
                            "no_hit_with_source": sum(
                                r["ranges"] != "0" and "1" not in r["hits"]
                                for r in group
                            ),
                            "no_source": sum(r["ranges"] == "0" for r in group),
                            "avg_tokens": round(
                                statistics.mean(int(r["tokens"]) for r in group), 1
                            ),
                            "p50_ms": round(statistics.median(times), 2),
                            "p95_ms": percentile(times, 0.95),
                        }
                    )
    save(folder / "summary.tsv", summaries)
    save(folder / "paired.tsv", comparisons)
    old = {
        r["key"].replace("rust", "ignore"): r["hits"]
        for r in check.read(HERE.parent / "scores.tsv")
        if r["variant"] == "task-4096" and r["key"].startswith("rust")
    }
    history = []
    for r in comparisons:
        if r["arm"] != "full" or r["budget"] != "task-4096" or r["key"] not in old:
            continue
        before, now = old[r["key"]], r["base"]
        idx = next(
            (i for i, (a, b) in enumerate(zip(before, now, strict=True)) if a != b),
            None,
        )
        history.append(
            {
                "key": r["key"],
                "archived": before,
                "baseline": now,
                "first_changed_ref": idx + 1 if idx is not None else "-",
                "baseline_stage": r["stages_before"][idx] if idx is not None else "-",
            }
        )
    assert len(history) == 150
    if (folder / "controls.tsv").exists():
        controls = {r["key"]: r for r in check.read(folder / "controls.tsv")}
        for row in history:
            control = controls[row["key"]]
            assert row["archived"] == control["saved"]
            assert row["baseline"] == control["0bbd8968"]
    save(folder / "history.tsv", history)


def timing(folder):
    rows = check.read(folder / "timing.tsv")
    assert len(rows) == 4 * (228 + 160)
    result = []
    for suite, repos in [
        ("frozen", {"ignore", "semver", "tiny", "base64"}),
        ("fresh", {"httpx", "jinja", "marshmallow"}),
    ]:
        for arm in ("base", "full"):
            expected = {
                r["key"]: r
                for r in check.read(folder / f"{suite}-{arm}.tsv")
                if r["variant"] == "task-4096"
            }
            for run in ("1", "2", "all"):
                selected = [
                    r
                    for r in rows
                    if r["arm"] == arm
                    and r["repo"] in repos
                    and run in ("all", r["repeat"])
                ]
                assert len(selected) == len(expected) * (2 if run == "all" else 1)
                assert all(expected[r["key"]]["hits"] == r["hits"] for r in selected)
                times = [float(r["ms"]) for r in selected]
                result.append(
                    {
                        "suite": suite,
                        "arm": arm,
                        "run": run,
                        "n": len(selected),
                        "p50_ms": round(statistics.median(times), 2),
                        "p95_ms": percentile(times, 0.95),
                    }
                )
    save(folder / "latency-summary.tsv", result)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    summarize(root)
    if (root / "timing.tsv").exists():
        timing(root)
