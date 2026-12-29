"""Separate client diagnostic. One tool-free continuation after missing terminal text."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path

from agent import run
from expanded import cases, events, packages
from finish import design

REQUEST = "Please finish your response using the information already available. If it is insufficient, say so."


def sessions(result):
    return {json.loads(line)["sessionID"] for line in result.stdout.splitlines()
            if line.startswith("{") and "sessionID" in json.loads(line)}


def diagnostic(task, result, seconds, resume):
    first = events(task, result, seconds)
    extra = dict(resumed=0, follow_stop="", follow_error="", total_seconds=seconds,
                 still_missing=first["final_empty"], combined_strict=first["final_strict"])
    if first["final_empty"] and first["stop"] == "stop" and not first["timeout"] and not first["errors"]:
        follow, total = resume(REQUEST)
        last = events(task, follow, total)
        assert not last["calls"]
        extra.update(resumed=1, follow_stop=last["stop"], follow_error=last["errors"],
                     total_seconds=total)
        if last["timeout"]:
            extra["follow_error"] = "timeout"
        elif not last["errors"]:
            ids = sessions(result)
            assert len(ids) == 1 and ids == sessions(follow)
            # Require joint evidence in the original run and both answer fields in the follow-up.
            extra.update(still_missing=last["final_empty"],
                         combined_strict=int(first["evidence"] and last["has_answer"] and last["has_file"]))
    return dict(**first, **extra)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sources", type=Path)
    p.add_argument("binary", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--port", type=int, default=18887)
    args = p.parse_args()
    tasks = list(cases())
    snapshots = packages(args.sources)

    def execute(i):
        task = tasks[i-1]
        prompt = task["query"] + " Reply with the answer and filename only."
        row = run(args.binary.resolve(), prompt, task["expected"], args.port,
                  files=snapshots[task["repo"]], focus=True,
                  recover=lambda *args: diagnostic(task, *args))
        return dict(id=i, repo=task["repo"], **row)

    with args.output.open("x") as f, ThreadPoolExecutor(2) as pool:
        for n, row in enumerate(pool.map(execute, [i for i, arm in design() if arm == "finish"])):
            if n == 0:
                writer = csv.DictWriter(f, list(row), delimiter="\t", lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            f.flush()


if __name__ == "__main__":
    main()
