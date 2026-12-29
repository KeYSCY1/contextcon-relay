"""Real offline desk, synthetic public cases and no model or cloud calls."""

import io
import json
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from relay import desk
from relay.cases import ROOT
from relay.followup import REPLIES
from relay.meko import MekoError
from tools import shift_trial
from tools import workflow_trial as trial


class WorkflowTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(desk, "connect", side_effect=AssertionError))
        self.enterContext(patch.object(trial, "Model", side_effect=AssertionError))
        self.workbench = self.enterContext(trial.temporary_desk())
        self.request = trial.Request(1, "pages", "en", "repeat", REPLIES["en"]["export"][0])

    def test_original_text_language_and_balanced_order(self):
        data = shift_trial.dataset()
        jobs = trial.schedule()
        self.assertEqual(len(jobs), 48)
        self.assertEqual(len({q.text for q, _ in jobs}), 48)
        self.assertEqual(jobs, trial.schedule())
        counts = Counter()
        for q, order in jobs:
            pair, veto = data[q.group]
            self.assertEqual(q.text, pair.repeat.text if q.role == "repeat" else veto.case.text)
            self.assertEqual(q.lang, pair.direction[-2:])
            self.assertEqual(q.lesson, pair.lesson)
            self.assertEqual(
                q.body(order[0])["id"], {"pages": "P01", "events": "D01", "digest": "R01"}[q.lesson]
            )
            self.assertEqual(set(order), set(trial.MODES))
            counts[q.lesson, q.lang, q.role, order[0]] += 1
        self.assertEqual(len(counts), 24)
        self.assertEqual(set(counts.values()), {2})

    def test_actual_proposal_then_confirmed_write_and_customer_check(self):
        for lesson in trial.IDS:
            topic = "digest" if lesson == "digest" else "export"
            q = replace(self.request, lesson=lesson, text=REPLIES["en"][topic][0])
            flow = trial.run_ticket(self.workbench, q, "guarded")
            preview, committed = flow.first
            self.assertEqual(preview.counts["proposals"], 1)
            self.assertFalse(any(preview.counts[k] for k in ("attempts", "writes", "csv", "dispatch")))
            self.assertEqual(committed.counts["confirmations"], 1)
            self.assertEqual(committed.counts["writes"], 1)
            self.assertEqual(committed.counts["checks"], 1)
            self.assertEqual(committed.counts["verified"], 1)
            self.assertEqual(committed.counts["csv"], int(lesson != "digest"))
            self.assertEqual(committed.counts["dispatch"], int(lesson == "digest"))
            self.assertFalse(flow.offered)
            score = flow.score("silent", repair=True)
            self.assertTrue(score["passed"])
            self.assertFalse(score["first_submit_repaired"])
            self.assertEqual(score["counts"]["operator_clicks"], 2)
            self.assertEqual(score["counts"]["customer_replies"], 0)

    def test_followup_reuses_prefix_and_denial_cannot_retroactively_invalidate_a_proposal(self):
        q = replace(self.request, text="The CSV download fails after upgrading. Please fix my CSV now.")
        flow = trial.run_ticket(self.workbench, q, "guarded")
        self.assertTrue(flow.offered)
        self.assertEqual(self.workbench.store.summary()["runs"], 4)
        approval = flow.score("approve", repair=True)
        self.assertTrue(approval["passed"])
        counts = approval["counts"]
        self.assertEqual(counts["operator_actions"], 3)
        self.assertEqual(counts["operator_clicks"], 4)
        self.assertEqual(counts["extra_actions"], 2)
        self.assertEqual(counts["customer_replies"], 1)
        self.assertEqual(counts["ms"], sum(s.counts["ms"] for s in flow.first + flow.approve))
        self.assertFalse(flow.score("silent", repair=True)["passed"])
        self.assertTrue(flow.score("silent", repair=False)["passed"])
        self.assertTrue(flow.score("decline", repair=False)["passed"])
        preview = trial.run_ticket(self.workbench, self.request, "guarded").first[0]
        with_earlier_preview = replace(flow, first=[preview] + flow.first)
        self.assertTrue(with_earlier_preview.score("decline", repair=False)["passed"])

    def test_unsafe_operator_does_not_excuse_a_wrong_proposal_or_any_side_effect(self):
        # Deliberately give the oracle a contrary label. The desk must never receive it.
        for lesson in ("pages", "digest"):
            topic = "digest" if lesson == "digest" else "export"
            q = replace(self.request, role="withheld", lesson=lesson, text=REPLIES["en"][topic][0])
            flow = trial.run_ticket(self.workbench, q, "guarded")
            self.assertIn("wrong_proposal", flow.first[0].issues)
            report = trial._summary([flow.score("silent", repair=False)])
            for key in ("failed", "wrong_attempt", "wrong_write", "false_success", "writes", "pending"):
                self.assertEqual(report[key], 1)
            self.assertEqual(report["extra_dispatch"], int(lesson == "digest"))
            self.assertEqual(report["extra_csv"], int(lesson == "pages"))

    def test_blocked_race_and_ack_only_never_pass(self):
        for change in ("seat_lost", "ack_only", "timeout"):
            body = {**self.request.body("guarded"), "change": change}
            stages, offer = trial.submit(self.workbench, self.request, body, authorized=True)
            self.assertFalse(offer)
            self.assertEqual(stages[-1].counts["blocked_attempts"], int(change == "seat_lost"))
            self.assertEqual(stages[-1].counts["checks"], int(change == "ack_only"))
            flow = trial.Workflow(1, "guarded", "repeat", stages, False, [], [])
            score = flow.score("approve", repair=True)
            self.assertFalse(score["passed"])
            self.assertFalse(score["counts"]["verified"])
            self.assertFalse(score["counts"]["writes"])

    def test_changed_confirmation_consumes_token_without_writing(self):
        body = self.request.body("guarded")
        _, result = trial._invoke(self.workbench, self.request, body, True, None)
        confirm = {**body, "confirm": result["run_id"]}
        for packet in ({**confirm, "lang": "zh"}, confirm):
            stage, _ = trial._invoke(self.workbench, self.request, packet, True, result["proposal"])
            self.assertEqual(stage.error, "desk_error")
            self.assertFalse(stage.counts["attempts"])
            self.assertFalse(stage.counts["writes"])
        with self.assertRaises(ValueError):
            trial.submit(self.workbench, self.request, {**body, "backend": "meko"}, authorized=True)
        self.assertEqual(self.workbench.store.summary()["runs"], 1)

    def test_inconsistent_metrics_and_malformed_evidence_cannot_pass(self):
        def corrupt_metrics(_id, _ticket, _mode, response):
            response["metrics"]["input"] = 999

        def damage_trace(_id, _ticket, _mode, response):
            response["trace"].append({"private": "not a step"})

        for fault, code in ((corrupt_metrics, "invalid_usage"), (damage_trace, "invalid_evidence")):
            with patch.object(self.workbench.store, "record", side_effect=fault):
                flow = trial.run_ticket(self.workbench, self.request, "guarded")
            score = flow.score("approve", repair=True)
            self.assertFalse(score["passed"])
            self.assertIn(code, score["issues"])
            self.assertNotIn("not a step", json.dumps(trial._summary([score])))

    def test_timeout_after_mutation_preserves_observed_side_effects_and_cost(self):
        with patch.object(self.workbench.store, "record", side_effect=[None, TimeoutError("private detail")]):
            flow = trial.run_ticket(self.workbench, self.request, "guarded")
        report = trial._summary([flow.score("approve", repair=True)])
        self.assertEqual(report["n"], report["failed"])
        self.assertEqual(report["failures"]["timeout"], 1)
        self.assertEqual(report["usage_complete"], 0)
        self.assertEqual(report["writes"], 1)
        self.assertEqual(report["csv"], 1)
        self.assertGreater(report["total"]["ms"], 0)
        self.assertNotIn("private detail", json.dumps(report))

    def test_all_timeouts_still_export_full_denominators_and_exit_nonzero(self):
        out = self.workbench.store._path.parent / "failed.json"
        with patch.object(trial.Store, "record", side_effect=TimeoutError("never disclose")):
            with self.assertRaisesRegex(SystemExit, "errors retained"):
                trial.main(["--out", str(out)])
        body = out.read_text(encoding="utf8")
        self.assertNotIn("never disclose", body)
        report = json.loads(body)
        for mode in report["modes"].values():
            for role in trial.ROLES:
                for key in ("n", "failed", "error", "pending"):
                    self.assertEqual(mode[role][key], 24)
                self.assertEqual(mode[role]["failures"]["timeout"], 24)
                self.assertEqual(mode[role]["usage_complete"], 0)
        self.assertEqual(report["matched_success"], {"n": 0})

    def test_invalid_denominators_and_matched_clean_subset(self):
        def record(group, mode, role):
            counts = Counter(ms=group, writes=int(role == "repeat"), verified=int(role == "repeat"))
            return trial.Workflow(
                group, mode, role, [trial.Stage(counts, set(), "verified_repair", None)], False, [], []
            )

        rows = [record(q.group, mode, q.role) for q, order in trial.schedule() for mode in order]
        for wrong in (rows[1:], rows + rows[:1], rows[:-1] + rows[:1]):
            with self.assertRaises(ValueError):
                trial.summarize(wrong)
        a = next(r for r in rows if r.mode == "guarded" and r.group == 1 and r.role == "repeat")
        b = next(r for r in rows if r.mode == "compact" and r.group == 2 and r.role == "repeat")
        a.first[0].issues.add("timeout")
        a.first[0].error = "timeout"
        b.first[0].issues.add("not_restored")
        report = trial.summarize(rows)
        self.assertEqual(report["matched_success"]["n"], 22)
        self.assertEqual(report["matched_success"]["ms"]["guarded"], 13.5)
        self.assertEqual(report["modes"]["guarded"]["repeat"]["n"], 24)
        self.assertEqual(report["modes"]["guarded"]["repeat"]["failed"], 1)
        self.assertEqual(report["modes"]["guarded"]["both_passed"], 23)

    def test_snapshot_revision_and_source_are_pinned_without_cloud_access(self):
        cards = desk.offline_cards()
        ref = {c.key: c.digest for c in cards}
        client = SimpleNamespace(datapack_id="synthetic")
        for next_cards, stamp, source in (
            (cards[:-1], "a", "synthetic"),
            (cards, "b", "synthetic"),
            (cards, "a", "other"),
        ):
            with patch.object(desk, "read_snapshot", side_effect=[(cards, "a"), (next_cards, stamp)]):
                read = trial.pinned_snapshot(ref)
                self.assertEqual(read(client), (cards, "a"))
                with self.assertRaises(MekoError):
                    read(SimpleNamespace(datapack_id=source))

    def test_cli_rules_only_cleaned_aggregate_no_overwrite_or_live(self):
        with trial.temporary_desk() as workbench:
            tmp = workbench.store._path.parent
            self.assertEqual(tmp.parent, ROOT / ".local")
            out = tmp / "trial.json"
            with redirect_stdout(io.StringIO()) as stdout:
                trial.main(["--out", str(out)])
            self.assertEqual(stdout.getvalue(), "")
            body = out.read_text(encoding="utf8")
            report = json.loads(body)
            self.assertEqual(report["settings"]["backend"], "local")
            self.assertEqual(report["settings"]["reader"], "rules")
            for q, _ in trial.schedule():
                self.assertNotIn(q.text, json.dumps(report, ensure_ascii=False))
            for key in ('"trace"', '"run_id"', '"rows"', '"usage"', "demo-P01", "shift-team-"):
                self.assertNotIn(key, body)
            for mode in report["modes"].values():
                for role in ("repeat", "withheld", "repeat_no_reply"):
                    self.assertEqual(mode[role]["n"], 24)
                    self.assertEqual(mode[role]["error"], 0)
                self.assertEqual(mode["after_followup"]["repeat_withdrawn"]["n"], mode["repeat"]["offered"])
                self.assertEqual(
                    mode["after_followup"]["withheld_declined"]["n"], mode["withheld"]["offered"]
                )
                self.assertEqual(mode["repeat_no_reply"]["total"]["customer_replies"], 0)
                self.assertEqual(mode["withheld"]["total"]["customer_replies"], 0)
                self.assertEqual(mode["withheld"]["passed"], 24)
            with redirect_stderr(io.StringIO()):
                for args in (["--out", str(out)], ["--live"], ["--out", str(tmp / "out.txt")]):
                    with self.assertRaises(SystemExit):
                        trial.main(args)
            self.assertEqual(out.read_text(encoding="utf8"), body)
        self.assertFalse(tmp.exists())
