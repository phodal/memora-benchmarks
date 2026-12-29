"""Additional illustration for the shorter Chinese phrase in the issue. Excluded from the paired test."""

import json
import random
import sys
from pathlib import Path

from agents import HERE, session
from grade import TOKENIZER
from replay import check
from report import save

QUESTION = "隐藏文件过滤经过哪些选项？"
PROMPT = (
    QUESTION
    + " 只依据仓库证据，简短回答，并按 path:line 引用各处依据。无依据时回答 UNKNOWN。"
)


def run(binary, repo, folder, output_limit=384):
    folder.mkdir(exist_ok=True)
    case = next(
        r for r in check.read(HERE.parent.parent / "cases.tsv") if r["id"] == "11"
    )
    output = []
    for i, arm in enumerate(
        random.Random(285).sample(["base", "full", "links-guard"], 3)
    ):
        file = folder / (arm + ".json")
        if not file.exists():
            data = session(
                binary, repo, arm, 4096, PROMPT, 18985, output_limit=output_limit
            )
            file.write_text(json.dumps(data, ensure_ascii=False))
        data = json.loads(file.read_text())
        assert len(data["reads"]) <= 1
        hits = "-"
        tokens = 0
        query = "-"
        if data["reads"]:
            query, cost, wire = data["reads"][0]
            hits, tokens, _ = check.measure(wire, repo, case, 4096, TOKENIZER)
            assert cost == tokens
        output.append(
            {
                "order": i,
                "arm": arm,
                "status": data["status"],
                "seconds": data["seconds"],
                "tools": " ".join(data["calls"]),
                "query": query,
                "hits": hits,
                "tokens": tokens,
                "answer": json.dumps(data["text"], ensure_ascii=False),
            }
        )
        print(arm, hits, tokens, data["status"], flush=True)
    save(folder / "original.tsv", output)


if __name__ == "__main__":
    run(*[Path(arg).resolve() for arg in sys.argv[1:4]], *map(int, sys.argv[4:]))
