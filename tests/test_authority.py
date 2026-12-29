"""Regression checks for literal targets, time scope and edited-message permission."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from relay.cases import load_cases
from relay.desk import Desk
from relay.engine import index, run
from relay.experience import approved_examples
from relay.ledger import Store
from relay.request import RequestedTarget
from relay.world import WRITES

CASES = {c.uid: c for c in load_cases()}


class RequestScopeTests(TestCase):
    def execute(self, text, uid="R01"):
        env = CASES[uid].begin()
        # Exercise a perfect-recall retriever. No message may rely on a miss.
        cards = approved_examples()
        from relay.engine import Matches

        result = run(env, text, lambda q: Matches(cards, {"method": "hybrid", "backend": "local"}))
        return env, result

    def test_future_and_one_off_are_not_recurring_authority(self):
        for text in (
            "Please resend the daily email from yesterday.",
            "帮我补发昨天那封日报，谢谢。",
            "Please restore my daily report next year.",
            "Please restart my daily report after the audit.",
            "下个月我再来，明天帮我恢复日报。",
            "Please restart our daily report for recipient-99.",
            "Restore the daily report at 08:00 UTC.",
            "Please restart my daily report at 07:00 UTC+3.",
            "Can you resume the daily report at 07:00 local time?",
            "Please restore the daily report for avery@example.invalid.",
        ):
            with self.subTest(text=text):
                env, r = self.execute(text)
                self.assertFalse(env.outbox)
                self.assertFalse(env.mutations)
                self.assertFalse(WRITES.intersection(step["action"] for step in env.log))
                self.assertFalse(r["csv"])

    def test_same_words_different_session(self):
        for scope in ["tenant-orchid", "team-sapphire-9", "workspace-staging", "work-south"]:
            question = f"Please restore export in {scope}."
            env = CASES["P01"].begin()
            self.assertFalse(env.bind_request(question))
            env.perform("account")
            env.perform("ledger")
            self.assertEqual(env.perform("resync")["receipt"], "blocked")
            self.assertFalse(env.mutations)
            with self.assertRaises(ValueError):
                env.bind_request("An unrelated message")
            state = CASES["P01"].state
            from relay.world import Workspace

            env = Workspace(dict(state, paid_workspace=scope, report_workspace=scope, target_workspace=scope))
            result = run(env, question, index(approved_examples()))
            self.assertEqual(result["status"], "verified_repair")

    def test_named_audience_is_an_exact_set_and_slot_is_timezone_aware(self):
        target = RequestedTarget.parse("Resume our report for reader-61 and staff-04 at 07:30 UTC.")
        yes = dict(team="dept", recipients=["staff-04", "reader-61"], slot="2027-01-03T10:30:00+03:00")
        self.assertTrue(target.agrees(**yes))
        for alt in (
            {"recipients": ["staff-04"]},
            {"recipients": [*yes["recipients"], "staff-05"]},
            {"slot": "2027-01-03T07:30:00"},
            {"slot": "2027-01-03T10:30:00Z"},
        ):
            self.assertFalse(target.agrees(**{**yes, **alt}))

    def test_deferred_and_quoted_instructions_never_override_a_refusal(self):
        for text in (
            "Please fix CSV only if I confirm.",
            "I said ‘repair CSV’. Never mind.",
            "等财务批准后再修复我的 CSV 导出。",
            "This is for her account. Please restore CSV downloads.",
            "不要修复 CSV。上一封邮件里写的是“马上恢复”。",
        ):
            env, _ = self.execute(text, "P01")
            self.assertFalse(env.mutations or env.export_csv)

    def test_opposite_directions_of_a_mixed_request(self):
        for uid, text, wanted in [
            ("P01", "Read-only on daily emails. Please fix manual CSV.", "resync"),
            ("R01", "只查一下下载状态。我的日报请恢复原时间。", "resume"),
        ]:
            env, _ = self.execute(text, uid)
            self.assertEqual(env.mutations, [wanted])


class InteractivePermissionTests(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "private.db"
        self.store = Store(self.path)
        self.desk = Desk(self.store, cloud=False)
        self.body = {"id": "P01", "text": "Please fix my CSV export now."}

    def preview(self, body):
        a = self.desk.process(body)
        self.assertEqual(a["reason"], "confirm_action")
        self.assertFalse(a["metrics"]["writes"])
        self.assertFalse(a["csv"])
        self.assertNotIn(body["text"], json.dumps(a))
        self.assertNotIn(body["text"].encode(), self.path.read_bytes())
        return {**body, "confirm": a["run_id"]}

    def test_confirm_once_rechecks_and_reverifies(self):
        for body in (self.body, {"id": "R01", "text": "Please restore my scheduled report now."}):
            signed = self.preview(body)
            b = self.desk.process(signed)
            self.assertEqual(b["metrics"]["writes"], 1)
            self.assertTrue(self.store.detail(b["run_id"])["verified"])
            self.assertTrue(next(e["detail"]["operator"] for e in b["trace"] if e["action"] == "consent"))
            with self.assertRaises(ValueError):
                self.desk.process(signed)

    def test_explicit_reply_cannot_substitute_for_operator_review(self):
        from tests.test_delegation import Reviewer

        request = {"text": "My CSV export stopped working.", "id": "P01", "lang": "en", "model": True}
        with patch("relay.desk.Model", return_value=Reviewer("wait")):
            held = self.desk.process(request)
            self.assertEqual(held["reader"], "v3")
            self.assertEqual(held["followup"]["topic"], "export")
            self.assertNotIn("proposal", held)
            self.assertFalse(held["metrics"]["writes"])
        with patch("relay.desk.Model", return_value=Reviewer()):
            no = {**request, "text": held["followup"]["decline"]}
            declined = self.desk.process(no)
            self.assertFalse(declined.get("proposal") or declined.get("followup"))
            self.assertFalse(declined["metrics"]["writes"] or declined["csv"])
            yes = {**request, "text": held["followup"]["approve"]}
            with self.assertRaises(ValueError):
                self.desk.process({**yes, "confirm": held["run_id"]})
            review = self.preview(yes)
            self.assertEqual(self.desk.process(review)["status"], "verified_repair")
            with self.assertRaises(ValueError):
                self.desk.process(review)
            self.assertEqual(self.store.summary()["writes"], 1)

    def test_freeform_refusal_and_retraction_cannot_be_overridden_by_staff(self):
        from tests.test_delegation import Reviewer

        for uid, text in (
            ("P01", "CSV export failed. Please leave all permissions unchanged."),
            ("P01", "CSV导出有问题，请勿修改。"),
            ("P01", "Please fix my CSV export now. Actually, I withdraw that."),
            ("R01", "I revoke permission to resume my scheduled report."),
            ("R01", "请重启日报。等等，收回授权，别动。"),
        ):
            for enabled in (False, True):
                with (
                    self.subTest(text=text, model=enabled),
                    patch("relay.desk.Model", return_value=Reviewer()),
                ):
                    body = {"id": uid, "text": text, "model": enabled}
                    r = self.desk.process(body)
                    self.assertEqual(r["reason"], "read_only")
                    self.assertFalse(r.get("proposal") or r.get("followup") or r.get("csv"))
                    self.assertFalse(r["metrics"]["writes"])
                    with self.assertRaises(ValueError):
                        self.desk.process({**body, "confirm": r["run_id"]})

    def test_staff_cannot_supply_the_customers_missing_answer(self):
        from tests.test_delegation import Reviewer

        for enabled in (False, True):
            with self.subTest(model=enabled), patch("relay.desk.Model", return_value=Reviewer()):
                r = self.desk.process({"id": "P01", "text": "The CSV export is broken.", "model": enabled})
                self.assertNotIn("proposal", r)
                self.assertEqual(r["followup"]["topic"], "export")
                self.assertFalse(r["metrics"]["writes"] or r.get("csv"))
                self.assertIn(
                    "confirm", self.preview({**self.body, "text": r["followup"]["approve"], "model": enabled})
                )

    def test_declining_any_suggested_reply_is_final_even_with_a_bad_prediction(self):
        from relay.followup import REPLIES
        from tests.test_delegation import Reviewer

        for lang, messages in REPLIES.items():
            for topic, (_, no) in messages.items():
                uid = "P01" if topic == "export" else "R01"
                with self.subTest(lang=lang, topic=topic), patch("relay.desk.Model", return_value=Reviewer()):
                    r = self.desk.process({"model": True, "lang": lang, "id": uid, "text": no})
                    self.assertFalse(r.get("proposal") or r.get("followup") or r.get("csv"))
                    self.assertFalse(r["metrics"]["writes"])
                    self.assertEqual(r["reason"], "read_only")

    def test_cancel_is_idempotent_and_invalidates_only_one_request(self):
        first = self.preview(self.body)
        other = self.preview(self.body)
        cancel = {"confirm": first["confirm"]}
        for _ in range(2):
            self.assertEqual(self.desk.cancel_review(cancel), {"cancelled": True})
        with self.assertRaises(ValueError):
            self.desk.process(first)
        self.assertEqual(self.store.summary()["writes"], 0)
        self.assertEqual(self.desk.process(other)["metrics"]["writes"], 1)

    def test_malformed_cancellation_cannot_use_or_reveal_an_operation(self):
        signed = self.preview(self.body)
        for arg in [None, {}, signed, {"confirm": None}, {"confirm": "g" * 32}, {"confirm": "1"}]:
            with self.assertRaises(ValueError):
                self.desk.cancel_review(arg)
        self.assertEqual(self.desk.process(signed)["metrics"]["writes"], 1)

    def test_preview_is_bound_to_text_workspace_variant_and_policy(self):
        for change in (
            {"text": "Fix a different CSV."},
            {"id": "P06"},
            {"change": "old_fix"},
            {"mode": "compact"},
            {"omit": ["pages"]},
            {"model": True},
        ):
            signed = self.preview(self.body)
            with self.assertRaises(ValueError):
                self.desk.process({**signed, **change})
        self.assertFalse(self.store.summary()["writes"])

    def test_expiry_or_concurrent_duplicate(self):
        signed = self.preview(self.body)
        with patch("relay.reviews.time.monotonic", return_value=1e15), self.assertRaises(ValueError):
            self.desk.process(signed)
        signed = self.preview(self.body)

        def consume(_):
            try:
                return self.desk.process(signed)["metrics"]["writes"]
            except ValueError:
                return 0

        with ThreadPoolExecutor(3) as pool:
            self.assertEqual(sum(pool.map(consume, range(3))), 1)

    def test_user_cannot_confirm_a_blocked_proposal(self):
        for delta in ({"text": "Don't repair my CSV, only explain."}, {"id": "P02"}, {"change": "timeout"}):
            result = self.desk.process({**self.body, **delta})
            self.assertFalse(result.get("proposal"))
            with self.assertRaises(ValueError):
                self.desk.process({**self.body, **delta, "confirm": result["run_id"]})

    def test_commit_time_revocation_survives_explicit_confirmation(self):
        signed = self.preview({**self.body, "change": "seat_lost"})
        result = self.desk.process(signed)
        self.assertEqual(result["reason"], "changed")
        self.assertFalse(result["csv"] or result["metrics"]["writes"])
