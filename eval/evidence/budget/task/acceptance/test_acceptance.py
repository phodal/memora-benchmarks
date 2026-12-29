"""Scoring tests keep unsupported and masked answers from receiving accidental credit."""

import json
import tempfile
import unittest
from pathlib import Path

from grade import TOKENIZER, grade
from replay import check


def response(span):
    line = "def counter(limit=8):"
    data = {
        "limit_bytes": 65536,
        "limit_tokens": 4096,
        "used_bytes": 0,
        "coverage": "evidence",
        "evidence": [
            {"path": "model.py", "start": 1, "end": 1, "excerpt": span or line}
        ],
    }
    while True:
        text = json.dumps(data)
        if data["used_bytes"] == len(text.encode()):
            return text
        data["used_bytes"] = len(text.encode())


class AcceptanceTests(unittest.TestCase):
    def result(self, answer, span=None, negative=False):
        wire = response(span)
        r = {
            "id": 1,
            "arm": "base",
            "lang": "en",
            "first": 4096,
            "text": answer,
            "reads": [["query", len(TOKENIZER.encode_ordinary(wire)), wire]],
            "status": "0",
            "calls": ["code_task"],
            "seconds": 1,
        }
        c = {
            "kind": "N" if negative else "S",
            "a": "8",
            "b": "model",
            "refs": "" if negative else "model.py:1",
            "repo": "tmp",
        }
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "model.py").write_text("def counter(limit=8):\n")
            return grade(r, c, root)

    def test_trace_separates_masked_lines_from_missing_and_visible_lines(self):
        page = {
            "paths": ["model.py"],
            "candidates": [[0, 1, 1]],
            "origins": ["search"],
            "packed": [[0, 1]],
            "selected": [0, 1],
        }
        masked = set()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "model.py").write_text("value = 42\n")
            hits, _, _ = check.measure(
                response("[redacted]"),
                root,
                {"refs": "model.py:1"},
                4096,
                TOKENIZER,
                masked=masked,
            )
        self.assertEqual(hits, "0")
        self.assertEqual(check.diagnose(page, "model.py:1", hits, masked), "M")
        with self.assertRaises(AssertionError):
            check.diagnose(page, "model.py:1", hits)
        with self.assertRaises(AssertionError):
            check.diagnose(page | {"origins": []}, "model.py:1", "1")

    def test_numbering_checks_all_coordinates_before_scoring(self):
        row = {
            "path": "test.py",
            "start": 42,
            "end": 44,
            "numbered_excerpt": "42|  a|b\n43|\n44|[redacted]",
        }
        self.assertEqual(check.decode_source(row)["excerpt"], "  a|b\n\n[redacted]")
        for update in (
            {"start": 41},
            {"end": 43},
            {"excerpt": "competing text"},
            {"numbered_excerpt": "42|a\n42|b\n44|c"},
            {"numbered_excerpt": "42|a\n43 b\n44|c"},
        ):
            with self.assertRaises(AssertionError):
                check.decode_source(row | update)

    def test_strict_requires_answer_citation_and_visible_source(self):
        self.assertEqual(self.result("8 in model.py:1")["strict"], 1)
        for response in ("", "8 in model.py:2", "9 in model.py:1", "8 in other.py:1"):
            self.assertEqual(self.result(response)["strict"], 0)
        self.assertEqual(self.result("8 in model.py:1", "[redacted]")["strict"], 0)
        with self.assertRaises(AssertionError):
            self.result("8 in model.py:1", "def counter(limit=99):")

    def test_negative_distinguishes_abstaining_agent_from_returned_source(self):
        r = self.result("UNKNOWN", negative=True)
        self.assertEqual(r["strict"], 1)
        self.assertEqual(r["evidence"], 0)
        self.assertEqual(self.result("", negative=True)["strict"], 0)
        self.assertEqual(self.result("UNKNOWN model.py:1", negative=True)["strict"], 0)
