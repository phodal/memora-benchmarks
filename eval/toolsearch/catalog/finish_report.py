"""Paired summaries of finish.py traces without treating prefaces as final answers."""
import csv
from pathlib import Path
import statistics
import sys

from finish import design


def report(path):
    with path.open() as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    if [(int(r["id"]), r["arm"]) for r in rows] not in (design(), design()[-10:], design()[:-10]):
        raise ValueError("Expected full run or incident split in seeded job order")
    pairs = {}
    for r in rows:
        calls = r["calls"].split(",")
        r["read_error"] = int("code_read!" in calls)
        r["repeat_search"] = int(calls.count("code_search") >= 2)
        r["silent_with_evidence"] = int(r["evidence"]) * int(r["empty"])
        r["client_error"] = int(bool(r["errors"]))
        pairs.setdefault(int(r["id"]), {})[r["arm"]] = r
    for metric in ("first_completed", "first_evidence", "evidence", "strict",
                   "final_strict", "empty", "final_empty", "silent_with_evidence",
                   "read_error", "repeat_search", "timeout", "client_error"):
        before = {i for i, p in pairs.items() if int(p["focus"][metric])}
        after = {i for i, p in pairs.items() if int(p["finish"][metric])}
        print(metric, len(before), len(after), "added", sorted(after-before),
              "removed", sorted(before-after))
    for arm in ("focus", "finish"):
        subset = [p[arm] for p in pairs.values()]
        print(arm, "median seconds", statistics.median(float(r["seconds"]) for r in subset),
              "failed calls", sum(int(r["failed_tools"]) for r in subset))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("finish.tsv"))
