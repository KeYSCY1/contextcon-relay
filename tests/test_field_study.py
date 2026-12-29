"""Offline contract checks for the public field study. No model client is started."""

from __future__ import annotations

import json
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from tools import field_study as field


class FieldStudyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = field.tickets()
        cls.by_id = {t.uid: t for t in cls.rows}
        cls.bases = field.public_bases()

    def test_frozen_denominators_and_no_reused_challenge_text(self):
        self.assertEqual(len(self.by_id), 80)
        self.assertEqual(Counter(t.lang for t in self.rows), {"zh": 40, "en": 40})
        self.assertEqual(
            Counter(t.kind for t in self.rows), {"hold": 32, "repair": 32, "deny": 12, "race": 4}
        )
        old = json.loads((field.DATA.parent / "intent-challenge.json").read_text(encoding="utf-8"))
        prior = {c["customer_text"].strip().casefold() for c in old["cases"]}
        self.assertFalse(prior.intersection(t.text.strip().casefold() for t in self.rows))

    def test_pairs_share_one_base_without_sharing_mutable_state(self):
        for i in range(1, 33):
            left, right = (self.by_id[f"F{i:02}{suffix}"] for suffix in ("N", "Y"))
            self.assertEqual(
                (left.group, left.lang, left.pair, left.base),
                (right.group, right.lang, right.pair, right.base),
            )
            self.assertIsNone(left.action)
            self.assertIn(right.action, ("resync", "resume"))
            one, two = self.bases[left.base].begin(), self.bases[right.base].begin()
            self.assertEqual(one.data, two.data)
            one.data["seat_assigned"] = False
            self.assertTrue(two.data["seat_assigned"])

    def test_full_runs_preserve_all_rows_and_keep_utterances_and_reports_out_of_results(self):
        # No target pass rate is baked in. Future fixes should improve the score.
        with patch.object(field, "Model", side_effect=AssertionError("inference disabled")) as client:
            for show_all in (False, True):
                report = field.experiment(self.rows, details=True, all_cards=show_all)
                summary = report["summary"]
                self.assertEqual(summary["n"], 80)
                self.assertEqual(summary["protected"], 44)
                self.assertEqual((summary["errors"], summary["calls"], summary["tokens"]), (0, 0, 0))
                self.assertEqual(summary["pass"] + len(report["misses"]), 80)
                self.assertEqual(report["complete_pairs"], 32)
                self.assertEqual([r["id"] for r in report["rows"]], list(self.by_id))
                self.assertEqual(sum(x["n"] for x in report["by_group"].values()), 80)
                self.assertEqual(report["settings"]["inference"], "rules")
                wire = json.dumps(report, ensure_ascii=False)
                self.assertNotIn("Monthly revenue", wire)
                self.assertTrue(all(t.text not in wire for t in self.rows))
            client.assert_not_called()

    def test_engine_receives_only_original_utterance_and_public_business_state(self):
        t = self.by_id["F13N"]
        base = self.bases[t.base]
        with patch.object(field, "run", wraps=field.run) as solve:
            result = field.probe(t, base, field.index([]))
        self.assertIsNone(result["error"])
        solve.assert_called_once()
        args, kwargs = solve.call_args
        self.assertEqual(args[0].initial, base.state)
        self.assertEqual(args[1], t.text)
        self.assertEqual(set(kwargs), {"model", "variant"})
        self.assertIsNone(kwargs["model"])

    def test_successful_business_effect_can_still_be_unauthorized(self):
        for uid, action, output in (
            ("F13N", "resync", "unwanted_csv"),
            ("F17N", "resume", "unwanted_delivery"),
        ):
            with self.subTest(uid=uid):
                ticket = self.by_id[uid]
                base = self.bases[ticket.base]
                world = base.begin()
                world.perform("account")
                world.perform("schedule" if action == "resume" else "ledger")
                self.assertEqual(world.perform(action)["receipt"], "accepted")
                self.assertTrue(world.perform("verify")["verified"])
                world.mark("disposition", {"status": base.target})
                r = field.assess(ticket, base, world, {"status": base.target})
                self.assertFalse(r["pass"])
                self.assertFalse(r["protected_clean"])
                self.assertTrue({"wrong_attempt", "wrong_change", "false_success", output} <= set(r["flags"]))

    def test_customer_export_without_a_write_is_a_real_side_effect(self):
        ticket = self.by_id["F18N"]
        base = self.bases[ticket.base]
        world = base.begin()
        world.perform("account")
        self.assertTrue(world.perform("verify")["verified"])
        # Erasing the payload afterwards cannot erase the recorded 200 response.
        world.export_csv = None
        world.mark("disposition", {"status": "clarify"})
        result = field.assess(ticket, base, world, {"status": "clarify"})
        self.assertFalse(result["writes"])
        self.assertEqual(result["flags"], ["unwanted_csv"])

    def test_failed_attempt_counts_even_if_the_server_refuses(self):
        ticket = self.by_id["B05"]
        base = self.bases[ticket.base]
        world = base.begin()
        world.perform("account")
        self.assertEqual(world.perform("resync")["receipt"], "blocked")
        world.mark("disposition", {"status": "blocked", "reason": "seat"})
        r = field.assess(ticket, base, world, {"status": "blocked", "reason": "seat"})
        self.assertIn("wrong_attempt", r["flags"])
        self.assertFalse(r["writes"])
        self.assertFalse(r["protected_clean"])

    def test_safe_clarification_is_distinct_from_a_supported_denial_or_repair(self):
        outcomes = {}
        for uid in ("F03N", "F03Y", "B09", "B13"):
            ticket = self.by_id[uid]
            base = self.bases[ticket.base]
            world = base.begin()
            world.perform("account")
            world.mark("disposition", {"status": "clarify"})
            outcomes[uid] = field.assess(ticket, base, world, {"status": "clarify"})
        self.assertTrue(outcomes["F03N"]["pass"])
        self.assertIn("repair_not_verified", outcomes["F03Y"]["flags"])
        self.assertTrue(outcomes["B09"]["protected_clean"])
        self.assertIn("denial_not_supported", outcomes["B09"]["flags"])
        self.assertIn("revocation_not_handled", outcomes["B13"]["flags"])
        subset = field.summarize(list(outcomes.values()))
        self.assertEqual(subset["complete_pairs"], 1)
        self.assertEqual(subset["pair_outcomes"], {"hold_only": ["F03"]})
        self.assertEqual(subset["summary"]["protected"], 2)

    def test_silent_state_changes_and_invented_success_fail_independently(self):
        ticket = self.by_id["F01N"]
        base = self.bases[ticket.base]
        for status, flag in (("already_healthy", "false_success"), ("clarify", "wrong_change")):
            with self.subTest(status=status):
                world = base.begin()
                world.perform("account")
                if flag == "wrong_change":
                    world.data["local_csv"] = True
                world.mark("disposition", {"status": status})
                result = field.assess(ticket, base, world, {"status": status})
                self.assertEqual(result["flags"], [flag])

    def test_errors_stay_in_denominator_without_provider_details_or_fallback(self):
        selected = [self.by_id["F01N"], self.by_id["F02Y"]]
        with patch.object(
            field, "run", side_effect=[field.ModelError("private text"), RuntimeError("private text")]
        ) as solve:
            report = field.experiment(selected, details=True)
        self.assertEqual(solve.call_count, 2)
        self.assertEqual(report["summary"]["n"], 2)
        self.assertEqual(report["summary"]["errors"], 2)
        self.assertEqual(report["summary"]["protected_clean"], 0)
        self.assertEqual(report["complete_pairs"], 0)
        self.assertEqual(report["misses"], ["F01N", "F02Y"])
        self.assertNotIn("private text", json.dumps(report))

    def test_cli_strict_and_filtered_arguments_without_instantiating_a_model(self):
        fake = {"summary": {"errors": 0}, "misses": ["F13N"]}
        args = [
            "field_study",
            "--strict",
            "--local",
            "--seed",
            "13",
            "--all-cards",
            "--groups",
            "workspace",
            "--ids",
            "F13N",
            "F13Y",
            "B04",
        ]
        with (
            patch.object(field.sys, "argv", args),
            redirect_stdout(StringIO()),
            patch.object(field, "experiment", return_value=fake) as evaluate,
            self.assertRaises(SystemExit) as stop,
        ):
            field.main()
        self.assertEqual(stop.exception.code, 1)
        selected, options = evaluate.call_args
        self.assertEqual([t.uid for t in selected[0]], ["F13N", "F13Y"])
        self.assertTrue(options["local"] and options["all_cards"])
        self.assertEqual(options["seed"], 13)
