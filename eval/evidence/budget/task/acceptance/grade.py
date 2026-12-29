"""Grade immutable local traces. Facts, exact citations and tool coverage are separate checks."""

import csv
import json
import re
import sys
from pathlib import Path

import tiktoken

from agents import HERE, check, schedule

CITATION = re.compile(r"([\w./-]+\.py):(?:L)?(\d+)(?:[-–](?:L)?(\d+))?")
TOKENIZER = tiktoken.get_encoding("cl100k_base")


def cites(text):
    for path, first, last in CITATION.findall(text):
        first = int(first)
        last = int(last or first)
        if 0 <= last - first <= 16:
            yield path.removeprefix("./"), first, last


def grade(r, c, repo):
    refs = [(f, int(n)) for f, n in (s.rsplit(":", 1) for s in c["refs"].split())]
    left = 4096
    seen = set()
    steps = []
    for i, (q, cost, wire) in enumerate(r["reads"]):
        page = json.loads(wire)
        limit = r["first"] if i == 0 else left
        assert i == 0 or r["first"] == 2048
        bits, tokens, _ = check.measure(wire, repo, c, limit, TOKENIZER)
        assert cost == tokens <= left
        left -= cost
        for span in check.source_rows(page):
            for n, line in enumerate(span["excerpt"].split("\n"), span["start"]):
                if line != "[redacted]":
                    seen.add((span["path"], n))
        steps.append(
            {"query": q, "tokens": cost, "hits": bits, "coverage": page["coverage"]}
        )
    text = r["text"].strip()
    citations = list(cites(text))
    evidence = all(s in seen for s in refs) if refs else not seen
    if refs:
        # The two substantive anchors are the argument and parameter, or
        # the default. The function boundary also has to be in the evidence.
        targets = [refs[1], refs[-1]] if c["kind"] == "X" else [refs[-1]]
        cited = all(
            any(f == path and start <= n <= end for f, start, end in citations)
            for path, n in targets
        )
        body = CITATION.sub("", text)
        facts = all(
            re.search(
                r"(?<![\w])" + re.escape(c[k]) + r"(?![\w])",
                body if c["kind"] == "X" or k == "a" else text,
                re.IGNORECASE,
            )
            for k in ("a", "b")
        )
        if c["kind"] == "X" and c["a"] == c["b"]:
            facts = (
                facts
                and len(
                    re.findall(
                        r"(?<![\w])" + re.escape(c["a"]) + r"(?![\w])",
                        body,
                        re.IGNORECASE,
                    )
                )
                >= 2
            )
        passed = facts and cited and evidence
    else:
        facts = text.strip(" `.*。").upper() == "UNKNOWN"
        cited = not citations
        passed = facts and cited
    strict = bool(passed and steps and r["status"] == "0")
    return {
        "id": r["id"],
        "repo": c["repo"],
        "kind": c["kind"],
        "lang": r["lang"],
        "first": r["first"],
        "arm": r["arm"],
        "status": r["status"],
        "seconds": r["seconds"],
        "calls": len(r["calls"]),
        "reads": len(steps),
        "tokens": 4096 - left,
        "evidence": int(evidence),
        "facts": int(facts),
        "cited": int(cited),
        "strict": int(strict),
        "no_final": int(not text),
        "tools": " ".join(r["calls"]),
        "trace": json.dumps(steps, ensure_ascii=False),
        "answer": json.dumps(text, ensure_ascii=False),
    }


def main(traces, projects):
    cases = {int(c["id"]): c for c in check.read(HERE / "fresh.tsv")}
    writer = None
    for i, task in enumerate(schedule()):
        r = json.loads((traces / f"{i:02}.json").read_text())
        assert task == (r["id"], r["lang"], r["first"], r["arm"])
        c = cases[r["id"]]
        row = grade(r, c, projects / c["repo"])
        if writer is None:
            writer = csv.DictWriter(
                sys.stdout,
                fieldnames=["order", *row],
                delimiter="\t",
                lineterminator="\n",
            )
            writer.writeheader()
        writer.writerow(dict(order=i, **row))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
