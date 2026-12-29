"""Check non-gold citations too, against unmasked coordinates delivered in that exact session."""

import json
import sys
from pathlib import Path

from grade import CITATION
from replay import check
from report import save


def audit(traces, output):
    rows = []
    for f in sorted(traces.glob("*.json")):
        session = json.loads(f.read_text())
        delivered = set()
        for _, _, wire in session["reads"]:
            for span in check.source_rows(json.loads(wire)):
                for n, line in enumerate(span["excerpt"].split("\n"), span["start"]):
                    if line != "[redacted]":
                        delivered.add((span["path"], n))
        for path, start, end in CITATION.findall(session["text"]):
            path = path.removeprefix("./")
            start = int(start)
            end = int(end or start)
            length = end - start + 1
            seen = sum(p == path and start <= n <= end for p, n in delivered)
            rows.append(
                {
                    "order": int(f.stem),
                    "id": session["id"],
                    "arm": session["arm"],
                    "first": session["first"],
                    "path": path,
                    "start": start,
                    "end": end,
                    "line_count": length,
                    "seen": seen,
                    "fully_delivered": int(length > 0 and seen == length),
                }
            )
    save(output, rows)


if __name__ == "__main__":
    audit(Path(sys.argv[1]), Path(sys.argv[2]))
