"""Real isolated OpenCode sessions. No labels or expected tools in prompts."""

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from replay import ARMS, FLAGS, HERE, POSTHOC, ROUND_TWO, check

sys.path.insert(0, str(HERE.parents[3] / "toolsearch/catalog"))
from agent import MODEL, SANDBOX

# Independent tasks, half in each language, alternating within each category.
SAMPLE = [2, 3, 5, 9, 29, 33, 35, 37, 58, 61, 62, 64, 14, 42, 19, 71, 22, 25, 52, 75]
INSTRUCTION = {
    "en": " Use repository evidence only. Give a concise answer with both values and cite each supporting file as path:line. If unsupported answer UNKNOWN.",
    "zh": " 只依据仓库证据，简短回答两个值，并按 path:line 引用各处依据。无依据时回答 UNKNOWN。",
}


def session(binary, repo, arm, first, prompt, port, *, output_limit=384):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home = root / "home"
        home.mkdir()
        model = "local/" + MODEL
        cfg = {
            "model": model,
            "small_model": model,
            "enabled_providers": ["local"],
            "permission": {"*": "deny", "memora_code_task": "allow"},
            "agent": {"build": {"steps": 4, "temperature": 0}},
            "provider": {
                "local": {
                    "npm": "@ai-sdk/openai-compatible",
                    "name": "Local",
                    "options": {
                        "baseURL": f"http://127.0.0.1:{port}/v1",
                        "apiKey": "local",
                    },
                    "models": {
                        MODEL: {
                            "name": MODEL,
                            "limit": {"context": 24576, "output": output_limit},
                            "tool_call": True,
                        }
                    },
                }
            },
            "mcp": {
                "memora": {
                    "type": "local",
                    "enabled": True,
                    "command": [
                        sys.executable,
                        str(HERE / "client.py"),
                        str(binary),
                        str(repo),
                        tmp,
                        str(first),
                    ],
                    "environment": {
                        "TIKTOKEN_CACHE_DIR": os.environ.get(
                            "TIKTOKEN_CACHE_DIR",
                            str(Path(tempfile.gettempdir()) / "data-gym-cache"),
                        ),
                        **dict(zip(FLAGS, (ARMS | POSTHOC)[arm])),
                    },
                }
            },
        }
        (home / "config.json").write_text(json.dumps(cfg))
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "LANG": "en_US.UTF-8",
            "TMPDIR": tmp,
            "OPENCODE_CONFIG": str(home / "config.json"),
            "OPENCODE_DISABLE_MODELS_FETCH": "1",
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
            "OPENCODE_DISABLE_DEFAULT_PLUGINS": "1",
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
            "OPENCODE_DISABLE_CLAUDE_CODE": "1",
            "OPENCODE_DISABLE_GIT": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
        started = time.monotonic()
        try:
            proc = subprocess.run(
                [
                    "/usr/bin/sandbox-exec",
                    "-p",
                    SANDBOX,
                    shutil.which("opencode"),
                    "run",
                    "--format",
                    "json",
                    "-m",
                    model,
                    prompt,
                ],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            output, status = proc.stdout, str(proc.returncode)
            if proc.returncode:
                print(proc.stderr[:250], file=sys.stderr)
        except subprocess.TimeoutExpired as exc:
            output, status = (exc.stdout or b"").decode(errors="replace"), "timeout"
        seconds = round(time.monotonic() - started, 2)
        reads = (
            [json.loads(s) for s in (root / "reads").read_text().splitlines()]
            if (root / "reads").exists()
            else []
        )
        text = ""
        calls = []
        for line in output.splitlines():
            if not line.startswith("{"):
                continue
            e = json.loads(line)
            part = e.get("part", {})
            if e["type"] == "tool_use":
                calls.append(part["tool"] + ":" + part["state"]["status"])
                text = ""
            elif e["type"] == "text":
                text += part["text"]
            elif e["type"] == "error":
                status = "error"
                print(str(e)[:250], file=sys.stderr)
        return {
            "status": status,
            "seconds": seconds,
            "calls": calls,
            "text": text,
            "reads": reads,
        }


def schedule():
    rng = random.Random(285)
    blocks = [
        (n, "zh" if i % 2 == 0 else "en", limit)
        for i, n in enumerate(SAMPLE)
        for limit in (4096, 2048)
    ]
    rng.shuffle(blocks)
    for n, lang, limit in blocks:
        for arm in rng.sample(["base", "full"], 2):
            yield n, lang, limit, arm


def run(binary, projects, out, port=18985):
    cases = {int(c["id"]): c for c in check.read(HERE / "fresh.tsv")}
    out.mkdir(exist_ok=True)
    for i, (n, lang, first, arm) in enumerate(schedule()):
        target = out / f"{i:02}.json"
        if target.exists():
            continue
        c = cases[n]
        repo = projects / c["repo"]
        result = session(
            binary,
            repo,
            arm,
            first,
            c[lang] + INSTRUCTION[lang],
            port,
            output_limit=1024 if ROUND_TWO else 384,
        )
        target.write_text(
            json.dumps(
                dict(id=n, lang=lang, first=first, arm=arm, **result),
                ensure_ascii=False,
            )
        )
        print(
            i,
            n,
            lang,
            first,
            arm,
            result["status"],
            result["seconds"],
            result["calls"],
            len(result["reads"]),
            result["text"][:100],
            flush=True,
        )


if __name__ == "__main__":
    run(*[Path(p).resolve() for p in sys.argv[1:4]], *map(int, sys.argv[4:]))
