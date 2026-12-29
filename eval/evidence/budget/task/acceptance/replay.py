"""Paired lexical code.task replay. Queries cross the wire without labels."""

import argparse
import csv
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import check
import structure

FLAGS = ["MEMORA_TASK_" + name for name in ("LINKS", "COVERAGE", "ABSTAIN")]
ARMS = {"base": "000", "links": "100", "coverage": "010", "both": "110", "full": "111"}
POSTHOC = {"links-guard": "101"}
ROUND_TWO = os.environ.get("TASK_EVAL_ROUND") == "2"
if ROUND_TWO:
    FLAGS += ["MEMORA_TASK_LOCAL_FORMS", "MEMORA_TASK_LINE_NUMBERS"]
    ARMS = {
        "base": "00000",
        "previous": "11100",
        "forms": "10110",
        "numbered": "10101",
        "full": "10111",
    }
    POSTHOC = {"boost": "11111", "links-guard": "10100"}
TREES = {
    "ignore": check.TREE,
    "semver": "0327a3ca1172b175670c11f781a2ed7c90e8efa1",
    "base64": "fc10d7aa1af519619cca7f081e7d8fb4c20a3d6b",
    "tiny": structure.TINY,
}


def suites(fresh):
    if fresh:
        cases = check.read(HERE / "fresh.tsv")
        for repo, tree in sorted({(c["repo"], c["tree"]) for c in cases}):
            yield repo, tree, [c for c in cases if c["repo"] == repo]
    else:
        for repo, tree in TREES.items():
            name = {"ignore": "../cases", "tiny": "tinydb"}.get(repo, repo)
            yield repo, tree, check.read(HERE.parent / (name + ".tsv"))


def run(args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("MEMORA_")}
    env.update(zip(FLAGS, (ARMS | POSTHOC)[args.arm]))
    env["MEMORA_TASK_TRACE"] = str(int(args.trace))
    with args.output.open("x") as stream:
        writer = None
        for repo, tree, cases in suites(args.fresh):
            rows = check.capture(
                args.root / repo,
                args.binary.resolve(),
                cases,
                tree=tree,
                prefix=repo,
                variants=["task-" + b for b in args.budgets.split(",")],
                env=env,
                audit=True,
                wire=True,
                trace=args.trace,
            )
            refs = {
                repo + c["id"] + lang: c["refs"] for c in cases for lang in ("zh", "en")
            }
            for r in rows:
                r["cross"] = int(
                    len({s.rsplit(":", 1)[0] for s in refs[r["key"]].split()}) > 1
                )
                r["repo"] = repo
                if not writer:
                    writer = csv.DictWriter(
                        stream, fieldnames=r, delimiter="\t", lineterminator="\n"
                    )
                    writer.writeheader()
                writer.writerow(r)
            stream.flush()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("arm", choices=ARMS | POSTHOC)
    p.add_argument("output", type=Path)
    p.add_argument("--fresh", action="store_true")
    p.add_argument("--trace", action="store_true")
    p.add_argument("--budgets", default="2048,4096,8192")
    run(p.parse_args())
