"""Exercise actual code.task handles and visibility changes on disposable source."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import tiktoken

from replay import ARMS, FLAGS, ROUND_TWO, check


def validate(binary, root, arm):
    repo = root / arm
    repo.mkdir()

    def git(*args):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Lab",
                "-c",
                "user.email=lab@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=repo,
            check=True,
        )

    git("init", "-q")
    api = repo / "api.py"
    actor = repo / "service.py"
    original = "def apply_fee(total):\n    return total + 874\n"
    api.write_text(
        "from service import apply_fee\nclass Invoice:\n    def price(self, amount):\n        return apply_fee(amount)\n"
    )
    actor.write_text(original)
    (repo / "denied.py").write_text("def apply_fee(x):\n    return x + 92756\n")
    git("add", ".")
    git("commit", "-qm", "Create pricing")
    ignore = repo / ".gitignore"
    ignore.write_text("denied.py\n")
    flags = dict(zip(FLAGS, ARMS[arm]))
    proc = subprocess.Popen(
        [
            binary,
            "--project",
            repo,
            "--db",
            root / (arm + ".db"),
            "--home",
            root / ("home-" + arm),
            "mcp",
            "--code",
            "--pin-tool",
            "code.task",
        ],
        env={**os.environ, **flags},
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    seq = 0

    def rpc(method, **params):
        nonlocal seq
        seq += 1
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not method.startswith("notifications/"):
            message["id"] = seq
        print(json.dumps(message), file=proc.stdin, flush=True)
        if "id" in message:
            for line in proc.stdout:
                answer = json.loads(line)
                if answer.get("id") == seq:
                    return answer["result"]
            raise RuntimeError("MCP exited")

    def call(name, **args):
        return rpc("tools/call", name=name, arguments=args)

    def lookup():
        response = call(
            "code.task",
            query="Invoice.price 调用 apply_fee 时传递什么参数？",
            lexical=True,
            budget_tokens=1024,
            budget_bytes=4096,
        )
        assert not response.get("isError")
        wire = response["content"][0]["text"]
        assert "denied.py" not in wire
        data = json.loads(wire)
        assert data["used_bytes"] == len(wire.encode()) <= 4096
        assert len(tiktoken.get_encoding("cl100k_base").encode_ordinary(wire)) <= 1024
        assert any(e.get("path") == "api.py" for e in data["evidence"])
        assert not any("92756" in row["excerpt"] for row in check.source_rows(data))
        for row in data["evidence"]:
            if row.get("path"):
                assert ("numbered_excerpt" in row) == (
                    ROUND_TWO and ARMS[arm][-1] == "1"
                )
        return [e for e in check.source_rows(data) if e.get("path") == "service.py"]

    try:
        rpc(
            "initialize",
            protocolVersion="2025-06-18",
            capabilities={},
            clientInfo={"name": "guard", "version": "1"},
        )
        rpc("notifications/initialized")
        rpc("tools/list")
        row = lookup()[0]
        handle = row["handle"]
        read = call("code.read", handle=handle)
        assert json.loads(read["content"][0]["text"])["text"] == row["excerpt"]
        locations = call(
            "code.task",
            query="Invoice.price 调用 apply_fee 时传递什么参数？",
            lexical=True,
            budget_tokens=1024,
            locations_only=True,
        )
        assert not locations.get("isError")
        points = json.loads(locations["content"][0]["text"])["evidence"]
        assert any(p.get("handle") for p in points)
        assert not any("numbered_excerpt" in p or "excerpt" in p for p in points)
        handle = lookup()[0]["handle"]
        actor.write_text(original.replace("874", "329"))
        assert call("code.read", handle=handle)["isError"]
        updated = lookup()
        # Numeric handles can also contain these digits. Check the delivered source.
        excerpts = [r["excerpt"] for r in updated]
        assert any("return total + 329" in source for source in excerpts), excerpts
        assert not any("874" in source for source in excerpts), excerpts
        ignore.write_text("service.py\ndenied.py\n")
        assert call("code.read", handle=updated[0]["handle"])["isError"]
        assert not lookup()
        ignore.write_text("denied.py\n")
        restored = lookup()[0]
        git("commit", "--allow-empty", "-qm", "Change HEAD")
        assert call("code.read", handle=restored["handle"])["isError"]
        print(
            arm,
            "valid read matched; hidden path absent; edit, ignore and changed HEAD rejected",
        )
    finally:
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for arm in ARMS:
            validate(Path(sys.argv[1]).resolve(), Path(tmp), arm)
