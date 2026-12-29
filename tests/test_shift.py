"""The shift is public. No deployment or model is involved in these checks."""

import json
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock, patch

from relay import engine, intake
from relay.experience import approved_examples
from relay.followup import REPLIES
from relay.grader import grade
from relay.meko import MekoError
from tools import shift_trial as study


class ShiftTests(TestCase):
    def test_all_accounts_can_be_repaired_in_isolation(self):
        people, teams = set(), set()
        cards = approved_examples()
        for pair, control in study.dataset().values():
            self.assertEqual(pair.repeat.state, control.case.state)
            self.assertNotEqual(pair.repeat.text, control.case.text)
            for customer in (pair.first, pair.repeat):
                self.assertNotIn(customer.state["authenticated_member"], people)
                self.assertNotIn(customer.state["target_workspace"], teams)
                people.add(customer.state["authenticated_member"])
                teams.add(customer.state["target_workspace"])
                topic = "digest" if pair.lesson == "digest" else "export"
                example = replace(customer, text=REPLIES["en"][topic][0])
                env = example.begin()
                out = intake.run(env, example.text, engine.index(cards))
                self.assertTrue(grade(example, env, out)["passed"])
                self.assertEqual(out["used"], pair.lesson)
        self.assertEqual((len(people), len(teams)), (48, 48))

    def test_rules_all_denominators_and_no_raw_trace(self):
        with patch("tools.shift_trial.cloud.discover", side_effect=AssertionError):
            data = study.execute()
        record = data["methods"]["rules"]
        self.assertEqual(record["withheld_local"]["n"], 24)
        self.assertEqual({v["n"] for v in record["arms"].values()}, {24})
        self.assertTrue(all(v["errors"] == 0 for v in record["arms"].values()))
        self.assertEqual(record["arms"]["hidden"]["same_card"], 0)
        self.assertEqual(record["arms"]["repeat"]["real_lookups"], 0)
        self.assertGreater(record["withheld_local"]["wrong_attempt"], 0)
        text = json.dumps(data)
        for marker in ("shift-team-", "shift-user-", "shift-notice-", "shift-member-", '"rows"', '"path"'):
            self.assertNotIn(marker, text)

    def test_stop_on_limits_without_replaying_calls(self):
        first = Mock(side_effect=MekoError("free_tier_limit_reached"))
        guard = study.QuotaGuard(None)
        for _ in range(2):
            with self.assertRaises(MekoError):
                guard.call(first)
        first.assert_called_once()
        second = Mock(return_value={"usage_error": "insufficient_scope"})
        guard = study.QuotaGuard(None)
        guard.call(second)
        with self.assertRaises(MekoError):
            guard.call(second)
        second.assert_called_once()
        guard = study.QuotaGuard(None)
        with self.assertRaises(MekoError):
            guard.call(Mock(side_effect=MekoError("timeout")))
        self.assertFalse(guard.stop)

    def test_time_difference_omits_either_failed_pair_only_in_clean_subset(self):
        def row(n, method, cost, **opts):
            return {
                "group": n,
                "arm": method,
                "seed": 41,
                "final_pass": True,
                "error": None,
                "usage_complete": True,
                "ms": cost,
                "tokens": 10,
                "steps": 2,
                "search_ms": 0,
                "model_ms": cost,
                **opts,
            }

        data = study._matched(
            [
                row(1, "repeat", 10),
                row(1, "first", 7),
                row(2, "repeat", 12),
                row(2, "first", 23, final_pass=False),
                row(3, "repeat", 1, error="search_error"),
                row(3, "first", 100),
            ],
            "first",
        )
        self.assertEqual(data["n"], 1)
        self.assertEqual(data["ms"]["median_change"], 3)
        self.assertEqual(data["ms"]["more"], 1)
