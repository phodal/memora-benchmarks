"""Apply the same observed Agent rewrites and short question to all three settings."""

import json
import os
import sys
from pathlib import Path

from original import QUESTION
from replay import ARMS, FLAGS, HERE, POSTHOC, check
from report import save


def compare(binary, repo, folder):
    case = next(
        r for r in check.read(HERE.parent.parent / "cases.tsv") if r["id"] == "11"
    )
    queries = [QUESTION]
    for name in ["original", "original-long"]:
        queries.extend(
            r["query"]
            for r in check.read(folder / (name + ".tsv"))
            if r["query"] != "-"
        )
    cases = [
        dict(case, id=str(i), zh=q)
        for i, q in enumerate(dict.fromkeys(queries), start=1)
    ]
    rows = []
    for arm in ["base", "full", "links-guard"]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("MEMORA_")}
        env.update(zip(FLAGS, (ARMS | POSTHOC)[arm]))
        env["MEMORA_TASK_TRACE"] = "1"
        scores = check.capture(
            repo,
            binary,
            cases,
            variants=["task-4096"],
            env=env,
            wire=True,
            trace=True,
            languages=("zh",),
        )
        for c, r in zip(cases, scores, strict=True):
            rows.append(
                {
                    "query": json.dumps(c["zh"], ensure_ascii=False),
                    "arm": arm,
                    "hits": r["hits"],
                    "stages": r["stages"],
                    "tokens": r["tokens"],
                }
            )
    save(folder / "short-queries.tsv", rows)


if __name__ == "__main__":
    compare(*(Path(s).resolve() for s in sys.argv[1:]))
