"""Summarize the 80 saved outcomes, pairing by scenario within each reading budget."""

import json
import statistics
import sys
from collections import Counter
from pathlib import Path

from replay import HERE, check
from report import save


def summarize(root):
    rows = check.read(root / "agents.tsv")
    assert len(rows) == 80
    cases = {r["id"]: r for r in check.read(HERE / "fresh.tsv")}
    groups = []
    pairs = []
    for first in ("4096", "2048"):
        by_arm = {}
        for arm in ("base", "full"):
            group = [r for r in rows if r["first"] == first and r["arm"] == arm]
            by_arm[arm] = {(r["id"], r["lang"]): r for r in group}
            assert len(group) == len(by_arm[arm]) == 20
            for r in group:
                steps = json.loads(r["trace"])
                assert int(r["tokens"]) == sum(s["tokens"] for s in steps) <= 4096
                assert len(steps) == int(r["reads"])
                assert first == "2048" or len(steps) <= 1
                if r["kind"] != "N":
                    anchors = cases[r["id"]]["refs"].split()
                    assert all(len(s["hits"]) == len(anchors) for s in steps)
                    assert int(r["evidence"]) == all(
                        any(s["hits"][i] == "1" for s in steps)
                        for i in range(len(anchors))
                    )
            for label, selected in [
                ("all", group),
                ("positive", [r for r in group if r["kind"] != "N"]),
                ("negative", [r for r in group if r["kind"] == "N"]),
            ]:
                groups.append(
                    dict(
                        first=first,
                        arm=arm,
                        group=label,
                        n=len(selected),
                        **{
                            col: sum(int(r[col]) for r in selected)
                            for col in (
                                "evidence",
                                "facts",
                                "cited",
                                "strict",
                                "calls",
                                "reads",
                                "no_final",
                            )
                        },
                        nonzero_status=sum(r["status"] != "0" for r in selected),
                        tool_errors=sum(r["tools"].count(":error") for r in selected),
                        avg_tokens=round(
                            statistics.mean(int(r["tokens"]) for r in selected), 1
                        ),
                        avg_seconds=round(
                            statistics.mean(float(r["seconds"]) for r in selected), 2
                        ),
                    )
                )
        for key, before in by_arm["base"].items():
            after = by_arm["full"][key]
            pairs.append(
                {
                    "id": key[0],
                    "lang": key[1],
                    "first": first,
                    "kind": before["kind"],
                    "base": before["strict"],
                    "full": after["strict"],
                    "change": int(after["strict"]) - int(before["strict"]),
                    "order_base": before["order"],
                    "order_full": after["order"],
                }
            )
    save(root / "agent-summary.tsv", groups)
    save(root / "agent-pairs.tsv", pairs)


def coordinates(traces, output):
    cases = {r["id"]: r for r in check.read(HERE / "fresh.tsv")}
    paths = Counter()
    for f in sorted(traces.glob("*.json")):
        session = json.loads(f.read_text())
        repo = cases[str(session["id"])]["repo"]
        for _, _, wire in session["reads"]:
            for span in check.source_rows(json.loads(wire)):
                for n, line in enumerate(span["excerpt"].split("\n"), span["start"]):
                    if line != "[redacted]":
                        paths[repo, span["path"], n] += 1
    with output.open("w") as f:
        for (repo, path, n), count in sorted(paths.items()):
            print(repo, path, n, count, sep="\t", file=f)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        summarize(Path(sys.argv[1]))
    else:
        coordinates(Path(sys.argv[1]), Path(sys.argv[2]))
