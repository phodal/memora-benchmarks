"""Rebuild isolated databases per block. Warm up before the timed 4K calls."""

import csv
import os
import sys
from pathlib import Path

from replay import ARMS, FLAGS, check, suites


def measure(binary, roots, stream):
    writer = None
    plain = {k: v for k, v in os.environ.items() if not k.startswith("MEMORA_")}
    for fresh in (False, True):
        for i, (repo, tree, cases) in enumerate(suites(fresh)):
            for j, arm in enumerate(
                ("base", "full", "full", "base")
                if i % 2 == 0
                else ("full", "base", "base", "full")
            ):
                env = {**plain, **dict(zip(FLAGS, ARMS[arm]))}
                rows = check.capture(
                    roots / ("fresh" if fresh else "frozen") / repo,
                    binary,
                    cases if j < 2 else list(reversed(cases)),
                    tree=tree,
                    prefix=repo,
                    variants=["task-4096"],
                    env=env,
                    wire=True,
                )
                for r in rows:
                    r.update(repo=repo, arm=arm, block=j, repeat=j // 2 + 1)
                    if writer is None:
                        writer = csv.DictWriter(
                            stream, fieldnames=r, delimiter="\t", lineterminator="\n"
                        )
                        writer.writeheader()
                    writer.writerow(r)
                stream.flush()


if __name__ == "__main__":
    with Path(sys.argv[3]).open("x") as stream:
        measure(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), stream)
