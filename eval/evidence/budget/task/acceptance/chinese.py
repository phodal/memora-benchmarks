"""Frozen Chinese-only probes, scored separately from the 4K benchmark."""

import os
import sys
from pathlib import Path

from replay import ARMS, FLAGS, HERE, ROUND_TWO, check
from report import save


def run(binary, repo, out):
    assert ROUND_TWO
    legacy = {r["id"]: r for r in check.read(HERE.parent.parent / "cases.tsv")}
    cases = [
        dict(legacy[r["ref"]], id=r["id"], zh=r["query"])
        for r in check.read(HERE / "round2/short.tsv")
    ]
    rows = []
    for arm, bits in ARMS.items():
        env = {k: v for k, v in os.environ.items() if not k.startswith("MEMORA_")}
        env.update(zip(FLAGS, bits))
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
                    "query": c["zh"],
                    "arm": arm,
                    "hits": r["hits"],
                    "stages": r["stages"],
                    "tokens": r["tokens"],
                    "ranges": r["ranges"],
                }
            )
    save(out, rows)


if __name__ == "__main__":
    run(*(Path(s).resolve() for s in sys.argv[1:]))
