"""Pair two focus builds with the original four-step OpenCode budget."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import random

from agent import run
from expanded import cases, events, packages


def design():
    # Previous 14 budget probes plus every strict focus loss and new silence.
    ids = sorted({3, 8, 13, 18, 23, 28, 33, 38, 41, 47, 55, 56, 57, 60,
                  3, 6, 7, 32, 47, 20, 56})
    rng = random.Random(29203)
    rng.shuffle(ids)
    jobs = []
    for i in ids:
        for arm in rng.sample(["focus", "finish"], 2):
            jobs.append((i, arm))
    return jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("focus", type=Path)
    parser.add_argument("finish", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=18887)
    parser.add_argument("--incident", action="store_true",
                        help="Repeat the last five pairs from the first server failure onward")
    args = parser.parse_args()
    snapshots = packages(args.sources)
    tasks = list(cases())

    def execute(job):
        i, arm = job
        task = tasks[i-1]
        prompt = task["query"] + " Reply with the answer and filename only."
        metrics = run(getattr(args, arm).resolve(), prompt, task["expected"], args.port,
                      files=snapshots[task["repo"]], focus=True,
                      observe=lambda result, seconds: events(task, result, seconds))
        return dict(id=i, repo=task["repo"], arm=arm, **metrics)

    with args.output.open("x") as f, ThreadPoolExecutor(2) as pool:
        for n, row in enumerate(pool.map(execute, design()[-10:] if args.incident else design())):
            if n == 0:
                writer = csv.DictWriter(f, list(row), delimiter="\t", lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            f.flush()


if __name__ == "__main__":
    main()
