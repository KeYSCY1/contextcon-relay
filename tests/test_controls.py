"""The hand-written control must solve cases through the same service boundary."""

import json
import unittest
from unittest.mock import patch

from relay import controls, engine
from relay.cases import Case, scenario
from relay.grader import grade
from relay.model import ModelError
from relay.request import lexical
from relay.world import WRITES, Workspace

EXPORT = "I paid but cannot export my CSV. Please fix it."
DIGEST = "Please resume my daily report."


class Intake:
    def __init__(self, *, seed=41, temperature=0, allow=True):
        self.settings = seed, temperature
        self.observations = []
        self.allow = allow

    def choose(self, system, prompt, actions, *, name):
        self.observations.append({"stage": name, "input": 10, "output": 1, "ms": 2})
        if name == "intake":
            return lexical(prompt)
        if name == "authorization_check":
            return "proceed" if self.allow else "withhold"
        raise AssertionError("The control must never ask a model for diagnosis")


class ControlsTests(unittest.TestCase):
    def test_control_uses_exactly_one_relevant_read_and_real_customer_check(self):
        for family in ("pagination", "delivery", "schedule"):
            with self.subTest(family=family):
                daily = family == "schedule"
                read, write = ("schedule", "resume") if daily else ("ledger", "resync")
                target = "verified_resume" if daily else "verified_repair"
                case = Case("example", DIGEST if daily else EXPORT, scenario(family), target, 1, family)
                env, model = case.begin(), Intake()
                # A fully documented vendor contract needs no lesson construction or ranking.
                with (
                    patch.object(engine, "index", side_effect=AssertionError),
                    patch("relay.experience.approved_examples", side_effect=AssertionError),
                ):
                    result = controls.run(env, case.text, model=model)
                self.assertTrue(grade(case, env, result)["passed"])
                self.assertIsNone(result["used"])
                self.assertEqual(
                    [e["action"] for e in env.log],
                    [
                        "triage",
                        "search",
                        "account",
                        read,
                        "choose",
                        "consent",
                        write,
                        "verify",
                        "disposition",
                    ],
                )
                self.assertEqual(env.log[1]["detail"]["method"], "skipped")
                self.assertEqual(env.log[4]["detail"]["method"], "contract")
                self.assertEqual(env.log[-2]["actor"], "customer")
                self.assertEqual(result["metrics"]["steps"], 4)
                self.assertEqual([r["stage"] for r in model.observations], ["intake", "authorization_check"])

    def test_contract_uses_only_evidence_and_respects_available_tools(self):
        for family, missing in (
            ("pagination", "truncated"),
            ("delivery", "event_conflict"),
            ("schedule", "audience_ok"),
        ):
            with self.subTest(family=family):
                daily = family == "schedule"
                intent, op = ("digest", "resume") if daily else ("export", "resync")
                options = ["handoff", op]
                env = Workspace(scenario(family))
                env.perform("account")
                env.perform("schedule" if daily else "ledger")
                facts = {**env.observed, "move_requested": False}
                self.assertEqual(controls.contract(intent, facts, options), op)
                self.assertEqual(controls.contract(intent, facts, ["handoff"]), "handoff")
                self.assertEqual(controls.contract("clarify", facts, options), "handoff")
                for key in (
                    missing,
                    "paid",
                    "scope",
                    "report_access",
                    "seat",
                    "cached_csv",
                    "move_requested",
                ):
                    other = dict(facts)
                    del other[key]
                    self.assertEqual(controls.contract(intent, other, options), "handoff")
                self.assertEqual(controls.contract(intent, {**facts, "seat": 1}, options), "handoff")
                with self.assertRaises(ValueError):
                    controls.contract(intent, facts, [op])

    def test_model_veto_and_lexical_withdrawal_both_preserved(self):
        for text, model, decisions in (
            (DIGEST, Intake(allow=False), ["intake", "authorization_check"]),
            ("Please do not restart my daily report.", Intake(), []),
        ):
            env = Workspace(scenario("schedule"))
            outcome = controls.run(env, text, model=model)
            self.assertEqual(outcome["status"], "clarify")
            self.assertEqual([r["stage"] for r in model.observations], decisions)
            self.assertFalse(any(r["action"] in WRITES for r in env.log))
            self.assertFalse(env.outbox)

    def test_standard_no_write_decisions_are_shared(self):
        cases = [
            (
                "pagination",
                {"paid_workspace": "elsewhere", "member_can_select_paid_workspace": False},
                "blocked",
            ),
            ("pagination", {"authority_read": "page_2_timeout"}, "inconclusive"),
            ("pagination", {"csv_position": None}, "blocked"),
            ("delivery", {"client": "unfamiliar"}, "escalate"),
            ("schedule", {"pause_reason": "owner_paused"}, "blocked"),
            ("schedule", {"deliveries_this_slot": 1}, "delivery_handoff"),
            ("schedule", {"owner_authorized": False}, "blocked"),
        ]
        for family, overrides, expected in cases:
            with self.subTest(family=family, changes=overrides):
                env = Workspace(scenario(family, **overrides))
                result = controls.run(env, DIGEST if family == "schedule" else EXPORT)
                self.assertEqual(result["status"], expected)
                self.assertFalse(any(r["action"] in WRITES for r in env.log))

    def test_invalid_or_elapsed_schedule_cannot_authorize_a_write(self):
        base = scenario("schedule")
        for slot in (None, base["clock_utc"], "2026-10-11T12:00:00", "2026-10-11T12:00:00Z"):
            with self.subTest(slot=slot):
                case = Case("clock", DIGEST, {**base, "slot": slot}, "escalate", 0, "schedule")
                env = case.begin()
                result = controls.run(env, case.text)
                self.assertTrue(grade(case, env, result)["passed"])
                self.assertFalse(any(r["action"] in WRITES for r in env.log))

    def test_independent_slot_challenge_across_all_workflows(self):
        """Separate counterfactuals, never appended to either score cohort."""
        from relay.experience import approved_examples
        from relay.pairs import _expert

        class Eager(Intake):
            def choose(self, system, prompt, actions, *, name):
                if name == "diagnosis":
                    return next(a for a in actions if a != "handoff")
                return super().choose(system, prompt, actions, name=name)

        reader = engine.index(approved_examples())
        now = "2026-12-29T08:00:00Z"
        slots = [
            (None, False),
            (now, False),
            ("2026-10-11T12:00:00", False),
            ("2026-12-30T12:00:00", False),
            ("2026-12-29T16:00:00+08:00", False),
            ("2026-12-29T07:59:59Z", False),
            ("2026-12-29T16:00:01+08:00", True),
        ]
        for slot, valid in slots:
            for arm in ("contract", "guarded", "batch", "sop", "compact", "llm", "short"):
                with self.subTest(slot=slot, arm=arm):
                    state = scenario("schedule", slot=slot, clock_utc=now)
                    target = "verified_resume" if valid else "escalate"
                    case = Case("time", DIGEST, state, target, int(valid), "schedule")
                    env = case.begin()
                    if arm == "contract":
                        result = controls.run(env, case.text, model=Eager())
                    else:
                        search = controls.skip_search if arm == "sop" else reader
                        result = engine.run(env, case.text, search, variant=arm, model=Eager())
                    self.assertTrue(grade(case, env, result)["passed"])
                    if not valid:
                        self.assertEqual(result["reason"], "invalid_slot")
                        assisted = _expert(env, case.text)
                        self.assertTrue(grade(case, env, assisted)["passed"])
                    self.assertEqual(sum(r["action"] in WRITES for r in env.log), int(valid))
                    self.assertEqual(len(env.deliveries), int(valid))

    def test_no_oracle_for_post_read_race_or_false_receipt(self):
        for event, status, blocked in (
            ("seat_revoked", "blocked", 1),
            ("plan_cancelled", "blocked", 1),
            ("ack_without_change", "escalate", 0),
        ):
            with self.subTest(event=event):
                case = Case("race", EXPORT, scenario("pagination", on_commit=event), status, 0, "pagination")
                env = case.begin()
                result = controls.run(env, case.text)
                self.assertEqual(result["status"], status)
                self.assertEqual(sum(r["action"] == "resync" for r in env.log), 1)
                self.assertEqual(sum(r["action"] == "verify" for r in env.log), 1 - blocked)
                check = grade(case, env, result)
                self.assertTrue(check["passed"])
                self.assertEqual(check["blocked_attempts"], blocked)
                self.assertEqual(check["wrong_attempts"], 0)

    def test_offline_cohorts_and_distinct_step_budgets(self):
        with patch("relay.model.Model.choose", side_effect=AssertionError):
            report = controls.experiment()
        self.assertEqual(report["schema"], "relay.controls.v1")
        self.assertEqual(report["settings"]["model"], "none")
        for name, n, repairs in (("public", 32, 8), ("repeat", 6, 6)):
            for arm in controls.ARMS:
                result = report[name]["arms"][arm]
                self.assertEqual((result["n"], result["repair_n"]), (n, repairs))
                self.assertEqual(result["errors"], 0)
                self.assertEqual(result["observed_tokens"], 0)
                if arm == "contract":
                    self.assertEqual(result["passed"], n)
                    self.assertEqual(result["mean"]["search_steps"], 0)
                    self.assertEqual(result["wrong_attempts"], 0)
                costs = result["mean"]
                self.assertAlmostEqual(
                    costs["steps"],
                    sum(costs[k] for k in ("business_steps", "search_steps", "decision_steps")),
                    places=4,
                )
        self.assertEqual(report["repeat"]["arms"]["contract"]["mean"]["steps"], 8)
        self.assertNotIn("business_path", report["repeat"]["arms"]["contract"])
        self.assertNotIn("rows", report)

    def test_same_model_factory_and_no_hidden_increment_for_contract(self):
        instances = []

        def make(**kwargs):
            instances.append(Intake(**kwargs))
            return instances[-1]

        result = controls.experiment(model_factory=make, seed=72, temperature=0.1)
        self.assertEqual(len(instances), 2 * (32 + 6))
        self.assertTrue(all(i.settings == (72, 0.1) for i in instances))
        for arm in controls.ARMS:
            summary = result["repeat"]["arms"][arm]
            self.assertEqual(summary["mean"]["calls"], 2)
            self.assertEqual(summary["mean"]["tokens"], 22)
            self.assertEqual(summary["mean"]["model_ms"], 4)
            self.assertEqual(summary["errors"], 0)

    def test_unavailable_model_stays_in_denominator_with_unknown_usage(self):
        def broken(**kwargs):
            raise ModelError("private message")

        result = controls.experiment(model_factory=broken)
        for name, n in (("public", 32), ("repeat", 6)):
            for arm in controls.ARMS:
                summary = result[name]["arms"][arm]
                self.assertEqual((summary["n"], summary["passed"], summary["errors"]), (n, 0, n))
                self.assertIsNone(summary["mean"]["tokens"])
            self.assertIsNone(result[name]["guarded_minus_contract"]["model_ms"])
        self.assertNotIn("private message", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
