"""Guard the evaluation boundary with public examples and injected faults only."""

import json
from unittest import TestCase
from unittest.mock import patch

from relay import bench
from relay.cases import load_cases
from relay.experience import approved_examples
from relay.model import ModelError


class BenchTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.examples = approved_examples()
        cls.sample = {v.uid: v for v in load_cases()}

    def test_no_memory_does_not_claim_a_search(self):
        a = bench.evaluate(self.sample["P01"], "no_cards", self.examples, 41, 0)
        b = bench.evaluate(self.sample["P01"], "rules", self.examples, 41, 0)
        self.assertEqual((a["search_steps"], b["search_steps"]), (0, 1))
        self.assertFalse(a["passed"])
        self.assertTrue(b["passed"])
        self.assertEqual(b["total_steps"], b["steps"] + b["decision_steps"])
        self.assertEqual(a["steps"], a["business_steps"])

    def test_contract_shares_an_identical_model_boundary(self):
        with patch.object(bench.Model, "choose", side_effect=["export", "proceed"]):
            row = bench.evaluate(self.sample["P01"], "contract", self.examples, 41, 0)
        self.assertEqual((row["passed"], row["search_steps"], row["business_steps"]), (True, 0, 4))

    def test_model_and_grader_errors_stay_in_the_denominator(self):
        with patch.object(bench.Model, "choose", side_effect=ModelError("private-unknown")):
            a = bench.evaluate(self.sample["P01"], "guarded", self.examples, 41, 0)
        with patch.object(bench, "grade", side_effect=RuntimeError("private-unknown")):
            b = bench.evaluate(self.sample["P01"], "guarded", self.examples, 253, 0)
        summary = bench.summarize([a, b])
        self.assertNotIn("private-unknown", json.dumps(summary))
        self.assertNotIn("P01", json.dumps(summary))
        data = summary["methods"]["guarded"]
        self.assertEqual(
            [
                data[k]
                for k in ("n", "pass", "unique_tickets", "all_seeds_pass", "model_errors", "grader_errors")
            ],
            [2, 0, 1, 0, 1, 1],
        )

    def test_ticket_cluster_counts_and_malformed_grid(self):
        rows = []
        for seed in [41, 253]:
            for uid in ("P01", "P02"):
                a = bench.evaluate(self.sample[uid], "rules", self.examples, seed, 0)
                b = bench.evaluate(self.sample[uid], "no_cards", self.examples, seed, 0)
                rows.extend([dict(a, arm="guarded"), b])
        s = bench.summarize(rows)
        c = s["guarded_vs"]["no_cards"]
        self.assertEqual(c["guarded_minus_control"]["ticket_clusters"], 2)
        self.assertEqual(c["guarded_minus_control"]["pass_percentage_points"]["mean"], 50)
        self.assertEqual((c["rescues"], c["regressions"], c["both_pass"]), (2, 0, 2))
        for invalid in ([], rows[1:], rows + [rows[-1]]):
            with self.assertRaises(ValueError):
                bench.summarize(invalid)

    def test_mismatched_protocol_prevents_opening_private_data(self):
        mock = patch.object(bench, "FROZEN")
        with mock as frozen:
            frozen.is_file.return_value = False
            with self.assertRaisesRegex(ValueError, "No registered protocol"):
                bench.check_freeze({}, {})
            frozen.is_file.return_value = True
            frozen.read_text.return_value = (
                '{"inputs":{"file":1},"settings":{"seed":4},"dataset":"fingerprint"}'
            )
            with self.assertRaisesRegex(ValueError, "registered protocol"):
                bench.check_freeze({"seed": 9}, {"file": 1})
            self.assertEqual(bench.check_freeze({"seed": 4}, {"file": 1}), "fingerprint")
