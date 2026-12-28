import json
import unittest

from navigation_structural import trace_rank


class NavigationStructuralTraceTests(unittest.TestCase):
    def test_ordering_can_promote_an_existing_range(self):
        case = {"id": "target", "path": "src/target.go", "start": 3}
        trace = {
            "paths": ["src/target.go", "src/other.go"],
            "candidates": [[0, 3, 3], [1, 5, 5]],
            "definitions": [[0, 3, 3]],
            "packed": [[0, 3], [1, 5]],
            "selected": [0, 2],
        }
        payload = {"evidence": [
            {"path": "src/other.go", "start": 5, "end": 5, "handle": "a"},
            {"path": "src/target.go", "start": 3, "end": 3, "handle": "b"},
        ]}
        result = trace_rank(["memora.task " + json.dumps(trace)], case, 2, payload)
        self.assertEqual(result["planner_stage"], "selected")
        self.assertEqual(result["planner_order_rank"], 1)
        self.assertEqual(result["definition_first_rank"], 1)
        self.assertEqual(result["distinct_first_rank"], 2)
        self.assertEqual([row["handle"] for row in payload["evidence"]], ["a", "b"])

    def test_ordering_cannot_restore_an_omitted_range(self):
        case = {"id": "target", "path": "src/target.go", "start": 3}
        trace = {
            "paths": ["src/target.go", "src/other.go"],
            "candidates": [[0, 3, 3], [1, 5, 5]],
            "definitions": [[0, 3, 3]],
            "packed": [[1, 5], [0, 3]],
            "selected": [0, 1],
        }
        payload = {"evidence": [
            {"path": "src/other.go", "start": 5, "end": 5, "handle": "a"},
        ]}
        result = trace_rank(["memora.task " + json.dumps(trace)], case, 0, payload)
        self.assertEqual(result["planner_stage"], "budget")
        self.assertEqual(result["planner_order_rank"], 0)
        self.assertEqual(result["definition_first_rank"], 0)
        self.assertEqual(result["fused_rank"], 0)
        self.assertEqual(result["distinct_first_rank"], 0)


if __name__ == "__main__":
    unittest.main()
