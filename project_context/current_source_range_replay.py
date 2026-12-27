"""Replay current-source hunk locators without a model or private data."""

import argparse
import csv
import json
import re
import tempfile
from pathlib import Path

from lifecycle import checkout, git
from protocol import server


RANGE = re.compile(r"^- (.+):(\d+)(?:-(\d+))?$", re.M)


def replay(binary, manifest, fixtures):
    rows = []
    with tempfile.TemporaryDirectory(prefix="memora-source-range-") as temporary:
        root = Path(temporary)
        for case in manifest:
            folder = root / case["id"]
            folder.mkdir()
            repo = checkout(case, folder, fixtures)
            database = folder / "handoff.db"
            home = folder / "home"
            head = git(repo, "rev-parse", "HEAD")
            state = {
                "source_session_id": f"{case['id']}-predecessor",
                "source_agent_id": "deterministic-predecessor",
                "source_sequence": 1,
                "objective": case["objective"],
                "summary": f"observed_line: {case['change'][0].strip()}",
                "decisions": [case["decision"]],
                "pending_steps": [case["next_step"]],
                "blockers": [case["blocker"]],
                "changed_files": [case["path"]],
                "head_commit": head,
            }
            with server(
                binary,
                repo,
                database,
                home,
                "--pin-tool",
                "session_handoff.create",
                "--pin-tool",
                "session_handoff.resume",
            ) as call:
                handoff, _ = call("session_handoff.create", **state)
                git(repo, "merge", "--ff-only", "--quiet", case["after_head"])
                payload, response_bytes = call(
                    "session_handoff.resume", id=handoff["portable_id"]
                )
            ranges = RANGE.findall(payload["brief"])
            hit = any(
                path == case["path"]
                and int(start) <= case["new_line"] <= int(end or start)
                for path, start, end in ranges
            )
            rows.append(
                {
                    "scenario": case["id"],
                    "repository": case["name"],
                    "language": case["language"],
                    "path": case["path"],
                    "expected_line": case["new_line"],
                    "range_count": len(ranges),
                    "hit": int(hit),
                    "response_bytes": response_bytes,
                }
            )
    return rows


def write_rows(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--manifest", type=Path, default=Path("continuity-history-100.json"))
    parser.add_argument("--fixtures", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    rows = replay(args.binary.resolve(), manifest, args.fixtures.resolve())
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        write_rows(args.output, rows)
    print(f"scenarios={len(rows)} current_source_range_hits={sum(row['hit'] for row in rows)}")


if __name__ == "__main__":
    main()
