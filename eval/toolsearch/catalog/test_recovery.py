import json
import subprocess
import unittest

from recovery import diagnostic
from test_expanded import CASE, call, finish, text


def response(*steps, session="same"):
    raw = "\n".join(json.dumps(dict(step, sessionID=session)) for step in steps)
    return subprocess.CompletedProcess([], 0, stdout=raw)


class Continuations(unittest.TestCase):
    def test_only_missing_terminal_normal_stop_is_eligible(self):
        for first in (response(call(), text("partial"), finish()),
                      response(call(), finish("length")), subprocess.TimeoutExpired([], 90)):
            row = diagnostic(CASE, first, 3, self.fail)
            self.assertEqual(row["resumed"], 0)

    def test_evidence_and_follow_up_are_both_required(self):
        for evidence, answer, expected in [
            ("Orbit planet.py", "Orbit planet.py", 1),
            ("Orbit", "Orbit planet.py", 0),
            ("Orbit planet.py", "Orbit", 0),
        ]:
            first = response(text("preface"), call(evidence), finish())
            row = diagnostic(CASE, first, 3, lambda _: (response(text(answer), finish()), 4))
            self.assertEqual((row["strict"], row["final_empty"], row["combined_strict"]),
                             (0, 1, expected))

    def test_session_switch_or_tool_call_fails(self):
        for retry in (response(text("x"), session="different"), response(call(), finish())):
            with self.assertRaises(AssertionError):
                diagnostic(CASE, response(call(), finish()), 3, lambda _: (retry, 4))


if __name__ == "__main__":
    unittest.main()
