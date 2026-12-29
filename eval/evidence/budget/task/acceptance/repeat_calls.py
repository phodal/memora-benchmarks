"""Replay only successful Agent calls on another binary. Never infer new Agent answers."""

import csv
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from grade import TOKENIZER
from replay import ARMS, FLAGS, HERE, POSTHOC, ROUND_TWO, check


def replay(binary, repo, flags, session, compare_case=None):
    with (
        tempfile.TemporaryDirectory() as tmp,
        subprocess.Popen(
            [
                binary,
                "--project",
                repo,
                "--home",
                Path(tmp) / "memora",
                "--db",
                Path(tmp) / "db",
                "mcp",
                "--code",
                "--pin-tool",
                "code.task",
            ],
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={
                **{k: v for k, v in os.environ.items() if not k.startswith("MEMORA_")},
                **dict(zip(FLAGS, flags)),
            },
        ) as proc,
    ):

        def rpc(method, **params):
            msg = {"jsonrpc": "2.0", "method": method, "params": params}
            if not method.startswith("notifications/"):
                msg["id"] = 1
            print(json.dumps(msg), file=proc.stdin, flush=True)
            if "id" in msg:
                for line in proc.stdout:
                    answer = json.loads(line)
                    if answer.get("id") == 1:
                        return answer["result"]
                raise RuntimeError("MCP exited")

        rpc(
            "initialize",
            protocolVersion="2025-06-18",
            clientInfo={"name": "trace", "version": "1"},
            capabilities={},
        )
        rpc("notifications/initialized")
        rpc("tools/list")
        left = 4096
        for i, (query, _, original) in enumerate(session["reads"]):
            limit = session["first"] if i == 0 else left
            if limit < 512:
                yield "exhausted"
                continue
            reply = rpc(
                "tools/call",
                name="code.task",
                arguments={"query": query, "lexical": True, "budget_tokens": limit},
            )
            assert not reply.get("isError")
            text = reply["content"][0]["text"]
            used = len(TOKENIZER.encode_ordinary(text))
            assert used <= limit
            left -= used
            if compare_case is None:
                yield "same" if text == original else "different"
            else:
                bits, _, _ = check.measure(text, repo, compare_case, limit, TOKENIZER)
                count = len(check.source_rows(json.loads(text)))
                yield f"{bits or '-'}:{used}:{count}"
        proc.stdin.close()


def run(binary, projects, traces):
    cases = {int(r["id"]): r for r in check.read(HERE / "fresh.tsv")}
    w = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    w.writerow(
        [
            "order",
            "id",
            "arm",
            "reads",
            "built_again",
            "plain_hits_tokens_ranges" if ROUND_TWO else "without_role_boost",
        ]
    )
    for f in sorted(traces.glob("*.json")):
        session = json.loads(f.read_text())
        case = cases[session["id"]]
        repo = projects / case["repo"]
        flags = ARMS[session["arm"]]
        current = list(replay(binary, repo, flags, session))
        alternate = (
            list(
                replay(binary, repo, ARMS["forms"], session, case)
                if ROUND_TWO
                else replay(binary, repo, POSTHOC["links-guard"], session)
            )
            if session["arm"] == "full"
            else []
        )
        w.writerow(
            [
                int(f.stem),
                session["id"],
                session["arm"],
                len(session["reads"]),
                " ".join(current),
                " ".join(alternate) or "-",
            ]
        )
        sys.stdout.flush()


if __name__ == "__main__":
    run(*[Path(arg).resolve() for arg in sys.argv[1:]])
