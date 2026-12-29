"""Exercise the local prior-knowledge comparison with and without a model."""

import json
from unittest import TestCase
from unittest.mock import patch

from relay import bench
from relay.model import ModelError
from tools.known_fixes import experiment


class KnownFixes(TestCase):
    def test_offline_runs_have_equal_evidence_and_one_extra_lookup(self):
        with patch.object(bench.Model, "choose", side_effect=AssertionError):
            report = experiment()
        self.assertEqual(report["settings"]["model"], "none")
        for k, n in [("public", 32), ("repeat", 6)]:
            for arm in report[k]["arms"].values():
                self.assertEqual((arm["passed"], arm["n"]), (n, n))
                self.assertEqual(arm["observed_tokens"], 0)
                self.assertEqual(arm["errors"], 0)
                self.assertEqual(arm["wrong_attempts"], 0)
                self.assertEqual(arm["unwanted_writes"], 0)
        self.assertEqual(report["repeat"]["business_path_changed"], 0)
        self.assertEqual(report["repeat"]["guarded_minus_contract"]["steps"], 1)
        self.assertEqual(report["repeat"]["guarded_minus_contract"]["search_steps"], 1)
        self.assertEqual(report["public"]["arms"]["contract"]["mean"]["search_steps"], 0)

    def test_service_errors_do_not_become_zero_cost_successes(self):
        with patch.object(bench.Model, "choose", side_effect=ModelError("private-payload")):
            data = experiment(model=True)
        self.assertNotIn("private-payload", json.dumps(data))
        self.assertNotIn("customer_text", json.dumps(data))
        self.assertNotIn('business_path"', json.dumps(data))
        for arm in data["repeat"]["arms"].values():
            self.assertEqual(arm["n"], 6)
            self.assertEqual(arm["errors"], 6)
            self.assertEqual(arm["passed"], 0)
            self.assertIsNone(arm["mean"]["tokens"])
