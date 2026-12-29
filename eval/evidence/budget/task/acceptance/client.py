"""OpenCode-only read budget adapter, one real Memora process per session."""

import json
import subprocess
import sys
from pathlib import Path

import tiktoken


def serve(binary, project, home, first):
    tok = tiktoken.get_encoding("cl100k_base")
    left = 4096
    calls = 0
    with subprocess.Popen(
        [
            binary,
            "--project",
            project,
            "--home",
            str(home / "memora"),
            "--db",
            str(home / "db"),
            "mcp",
            "--code",
            "--pin-tool",
            "code.task",
        ],
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as proc:
        for line in sys.stdin:
            req = json.loads(line)
            call = req.get("method") == "tools/call"
            if call:
                args = req["params"].get("arguments", {})
                if (
                    req["params"]["name"] != "code.task"
                    or left < 512
                    or (calls and first == 4096)
                ):
                    print(
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": req["id"],
                                "result": {
                                    "isError": True,
                                    "content": [
                                        {
                                            "type": "text",
                                            "text": "No additional evidence budget.",
                                        }
                                    ],
                                },
                            }
                        ),
                        flush=True,
                    )
                    continue
                limit = first if not calls else left
                req["params"]["arguments"] = {
                    "query": args.get("query", ""),
                    "lexical": True,
                    "budget_tokens": limit,
                }
            print(json.dumps(req), file=proc.stdin, flush=True)
            if "id" not in req:
                continue
            for row in proc.stdout:
                reply = json.loads(row)
                if reply.get("id") != req["id"]:
                    continue
                if req["method"] == "tools/list":
                    tools = [
                        t for t in reply["result"]["tools"] if t["name"] == "code.task"
                    ]
                    assert len(tools) == 1
                    tools[0]["inputSchema"] = {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                    }
                    reply["result"]["tools"] = tools
                if call and "result" in reply and not reply["result"].get("isError"):
                    text = reply["result"]["content"][0]["text"]
                    cost = len(tok.encode_ordinary(text))
                    assert cost <= limit <= left
                    left -= cost
                    calls += 1
                    with (home / "reads").open("a") as f:
                        print(json.dumps([args["query"], cost, text]), file=f)
                print(json.dumps(reply), flush=True)
                break
        proc.stdin.close()


if __name__ == "__main__":
    serve(sys.argv[1], sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]))
