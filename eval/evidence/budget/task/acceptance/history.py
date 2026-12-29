"""Compare the archived 4K bitmap to two checkouts, two commit titles and historical flags."""

import os
import sys
from pathlib import Path

from replay import HERE, check
from report import save


def index(rows):
    result = {
        r["key"].replace("rust", "ignore"): r["hits"]
        for r in rows
        if r["variant"] == "task-4096"
        and r["key"].startswith(("rust", "ignore"))
        and r["hits"]
    }
    assert len(result) == 150
    return result


def history(archived, current, snapshot, alternate, industry, output):
    cases = [r for r in check.read(HERE.parent.parent / "cases.tsv") if r["refs"]]

    def capture(binary, repo, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("MEMORA_")}
        return index(
            check.capture(
                repo, binary, cases, variants=["task-4096"], env={**env, **extra}
            )
        )

    sets = {
        "saved": index(check.read(HERE.parent / "scores.tsv")),
        "b4bc3b24": capture(archived, snapshot),
        "b4bc3b24_title": capture(archived, alternate),
        "9aed4f92": index(check.read(industry / "rust.tsv")),
        "9aed4f92_flags": index(check.read(industry / "historical-flags.tsv")),
        "0bbd8968": capture(current, snapshot),
        "0bbd8968_title": capture(current, alternate),
        "0bbd8968_flags": capture(
            current,
            snapshot,
            MEMORA_CODE_DICTIONARY="1",
            MEMORA_EVIDENCE_ROUTES="0",
            MEMORA_EVIDENCE_STRUCTURAL="0",
        ),
    }
    save(
        output,
        [
            {"key": key, **{name: v[key] for name, v in sets.items()}}
            for key in sets["saved"]
        ],
    )


if __name__ == "__main__":
    history(*(Path(s).resolve() for s in sys.argv[1:]))
