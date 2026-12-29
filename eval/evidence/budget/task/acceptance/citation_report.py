"""Measure reference distances separately from retrieval and strict grading."""

import json
import sys
from collections import Counter
from pathlib import Path

from grade import cites
from replay import HERE, check
from report import save


def audit(folder):
    cases = {r["id"]: r for r in check.read(HERE / "fresh.tsv")}
    attempts = check.read(folder / "agents.tsv")
    assert len(attempts) == 80
    details = []
    summary = []
    for row in attempts:
        if row["kind"] == "N":
            continue
        anchors = cases[row["id"]]["refs"].split()
        required = [anchors[1], anchors[-1]] if row["kind"] == "X" else [anchors[-1]]
        text = json.loads(row["answer"])
        locations = list(cites(text))
        counts = Counter()
        for ref in required:
            path, number = ref.rsplit(":", 1)
            number = int(number)
            ranges = [(a, b) for p, a, b in locations if path == p]
            delta = min(
                (max(a - number, number - b, 0) for a, b in ranges), default=None
            )
            if delta is None:
                status = "no_path" if text else "empty"
            elif delta == 0:
                status = "hit"
            elif delta == 1:
                status = "off_one"
            else:
                status = "far"
            counts[status] += 1
            details.append(
                {
                    "order": row["order"],
                    "id": row["id"],
                    "first": row["first"],
                    "arm": row["arm"],
                    "required": ref,
                    "nearest_distance": delta if delta is not None else "-",
                    "status": status,
                    "single_exact": int((number, number) in ranges),
                }
            )
        assert (counts["hit"] == len(required)) == bool(int(row["cited"]))
    for limit in ("4096", "2048", "all"):
        for arm in ("base", "full"):

            def keep(r, limit=limit, arm=arm):
                return r["arm"] == arm and limit in (r["first"], "all")

            group = [r for r in details if keep(r)]
            positive = [r for r in attempts if keep(r) and r["kind"] != "N"]
            summary.append(
                {
                    "first": limit,
                    "arm": arm,
                    "anchors": len(group),
                    **{
                        k: sum(r["status"] == k for r in group)
                        for k in ["hit", "off_one", "far", "no_path", "empty"]
                    },
                    "single_exact": sum(r["single_exact"] for r in group),
                    "positive_sessions": len(positive),
                    "cited": sum(int(r["cited"]) for r in positive),
                    "cited_with_evidence": sum(
                        int(r["cited"]) * int(r["evidence"]) for r in positive
                    ),
                    "fact_match_failed_citation": sum(
                        r["facts"] == "1" and r["cited"] == "0" for r in positive
                    ),
                }
            )
    save(folder / "citations.tsv", details)
    save(folder / "citation-summary.tsv", summary)


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
