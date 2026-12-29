"""Pairing, measurement and redaction tests. No model server or Meko required."""

import json
import unittest
from collections import Counter
from dataclasses import replace
from unicodedata import normalize
from unittest.mock import patch

from relay import pairs
from relay.engine import Matches
from relay.experience import approved_examples
from relay.model import ModelError


class SimulatedModel:
    """Always try the offered read/write, including in arms with no card."""

    def __init__(self, **kwargs):
        self.observations = []

    def choose(self, system, prompt, actions, *, name):
        self.observations.append({"input": 10, "output": 1, "stage": name, "ms": 0.25})
        if name == "intake":
            if "withhold" in actions:
                return "fix_export" if "fix_export" in actions else "resume_schedule"
            return "export" if "CSV" in prompt else "digest"
        if name == "authorization_check":
            return "proceed"
        return actions[0]


class PairTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = approved_examples()

    def run_rules(self, **kwargs):
        return pairs.experiment(cards=self.cards, model_factory=None, **kwargs)

    def test_development_pairs_are_distinct_and_blocked(self):
        groups = pairs.groups()
        self.assertEqual(len(groups), 6)
        self.assertEqual(len({(g.lesson, g.direction) for g in groups}), 6)
        identities, tenants = set(), set()
        for g in groups:
            for c, lang in zip((g.first, g.repeat), g.direction.split("-")):
                identities.add(c.state["authenticated_member"])
                tenants.add(c.state["target_workspace"])
                self.assertEqual(c.text.isascii(), lang == "en")
                self.assertEqual(c.writes, 1)
                self.assertNotIn(c.target, c.text)
                a, b = c.begin(), c.begin()
                a.perform("account")
                self.assertFalse(b.log)
                self.assertEqual(a.initial, b.initial)
        self.assertEqual(len(identities), 12)
        self.assertEqual(len(tenants), 12)

    def test_scripted_handoff_rechecks_and_verifies(self):
        data = self.run_rules()
        self.assertEqual(data["settings"]["model"], "none")
        self.assertEqual(data["summary"]["verified_transfers"], 6)
        self.assertEqual(len(data["rows"]), 30)
        for r in data["rows"]:
            self.assertTrue(r["final_pass"], r)
            self.assertEqual(r["calls"], 0)
            self.assertEqual(r["writes"], 1)
            self.assertEqual(r["business_path"][-1], "verify")
            self.assertEqual(r["steps"], r["business_steps"] + r["decision_steps"] + r["search_steps"])
            self.assertEqual(r["steps"], r["auto_steps"] + r["expert_steps"])
            self.assertEqual(r["steps"], len(r["path"]))
            self.assertEqual(r["consent_steps"], 1)
            self.assertIn("consent", r["path"])
            self.assertEqual(r["search_steps"], int(r["arm"] != "sop"))
            if r["arm"] == "repeat":
                self.assertTrue(r["auto_pass"])
                self.assertFalse(r["expert"])
                self.assertEqual(r["used"], r["family"])
            elif r["arm"] in {"first", "hidden"}:
                self.assertNotIn(r["family"], r["visible"])
                self.assertFalse(r["auto_pass"])
                self.assertTrue(r["expert"])
                self.assertEqual(r["business_path"].count("account"), 2)
                self.assertEqual(r["path"][-1], "expert_disposition")

    def test_unassisted_agent_can_succeed_without_target_lesson(self):
        data = pairs.experiment(cards=self.cards, model_factory=SimulatedModel)
        self.assertEqual(data["settings"]["model"], "injected")
        self.assertEqual(data["summary"]["verified_sources"], 6)
        for r in data["rows"]:
            self.assertTrue(r["auto_pass"], r)
            self.assertFalse(r["expert"])
            self.assertEqual(r["tokens"], 11 * r["calls"])
            self.assertEqual(r["model_ms"], r["calls"] * 0.25)
            self.assertEqual(r["auto_ms"], r["ms"])
            self.assertEqual(r["business_steps"], 4)
        self.assertEqual(data["summary"]["repeat_minus"]["hidden"]["business_changed"], 0)

    def test_reader_never_gets_eval_labels_and_sop_never_calls_it(self):
        starts, searches, saved = [], [], []
        cards = self.cards

        class Reader:
            def __init__(self, agent):
                self.agent = agent
                starts.append(self)

            def __call__(self, query):
                searches.append((self.agent, query))
                # These hit details are not allowed into the shareable results.
                return Matches(cards, {"backend": "custom", "private_id": "do-not-print"})

            def log(self, result):
                saved.append((result["status"], result["trace"][-1]["action"]))
                return {"saved": True, "remote_metadata": "do-not-print"}

        data = self.run_rules(search_factory=Reader, log_search=True, classic=True)
        expected = pairs.groups()
        self.assertEqual(len(starts), 24)
        self.assertEqual(len(set(starts)), 24)
        self.assertEqual(len(saved), 24)
        self.assertTrue(all(last == "disposition" for _, last in saved))
        self.assertEqual(
            Counter(q for _, q in searches),
            Counter({normalize("NFKC", g.first.text): 1 for g in expected})
            + Counter({normalize("NFKC", g.repeat.text): 3 for g in expected}),
        )
        for g in expected:
            by_arm = {r["arm"]: r for r in data["rows"] if r["group"] == g.number}
            self.assertNotEqual(by_arm["first"]["agent"], by_arm["repeat"]["agent"])
            self.assertEqual(by_arm["hidden"]["agent"], by_arm["repeat"]["agent"])
            for a in ("first", "hidden"):
                self.assertEqual(set(by_arm[a]["visible"]), {"pages", "events", "digest"} - {g.lesson})
            self.assertEqual(len(by_arm["repeat"]["visible"]), 3)
            self.assertEqual(by_arm["sop"]["visible"], [])
        serialized = json.dumps(data, ensure_ascii=False, allow_nan=False)
        for token in (
            "tenant-",
            "person-",
            "recipient-",
            "do-not-print",
            expected[0].first.text,
            "Monthly revenue",
            self.cards[0].summary,
        ):
            self.assertNotIn(token, serialized)

    def test_default_v2_retrieval_adds_topic_but_not_root_cause(self):
        queries = []

        def lookup(query):
            queries.append(query)
            return Matches(self.cards, {})

        data = self.run_rules(search_factory=lambda agent: lookup)
        self.assertEqual(data["settings"]["intake"], "grounded-v2")
        self.assertEqual(len(queries), 24)
        self.assertEqual(sum(q.endswith(" CSV export") for q in queries), 16)
        self.assertEqual(sum(q.endswith(" scheduled report delivery") for q in queries), 8)
        self.assertTrue(all(not any(c.digest in query for c in self.cards) for query in queries))

    def test_stale_reader_revision_and_cloud_log_errors(self):
        stale = [replace(c, version=c.version + 1) for c in self.cards]

        class Reader:
            def __call__(self, query):
                return Matches(stale, {})

            def log(self, result):
                raise RuntimeError("provider secret")

        data = self.run_rules(search_factory=lambda agent: Reader(), log_search=True, group_limit=1)
        self.assertEqual(data["summary"]["verified_transfers"], 0)
        self.assertNotIn("provider secret", json.dumps(data))
        for r in data["rows"]:
            self.assertEqual(r["visible"], [])
            self.assertEqual(r["telemetry"], "off" if r["arm"] == "sop" else "error")
            self.assertTrue(r["final_pass"])

    def test_unavailable_model_does_not_disappear_or_become_zero_cost_success(self):
        class Failed(SimulatedModel):
            def choose(self, *args, **kwargs):
                raise ModelError("private configuration")

        data = pairs.experiment(cards=self.cards, model_factory=Failed, group_limit=1)
        self.assertEqual(len(data["rows"]), 5)
        self.assertTrue(all(r["error"] == "model_error" and not r["final_pass"] for r in data["rows"]))
        self.assertEqual(data["summary"]["arms"]["first"]["errors"], 1)
        self.assertIsNone(data["summary"]["repeat_minus"]["first"]["delta"]["tokens"])
        self.assertIsNone(data["summary"]["arms"]["first"]["mean"]["tokens"])
        self.assertNotIn("private configuration", json.dumps(data))

    def test_search_failure_included_and_redacted(self):
        def fail(query):
            raise TimeoutError("do-not-print")

        data = self.run_rules(search_factory=lambda agent: fail, group_limit=1)
        self.assertEqual(sum(r["error"] == "search_error" for r in data["rows"]), 4)
        self.assertEqual(data["summary"]["repeat_minus"]["sop"]["n"], 1)
        self.assertNotIn("do-not-print", json.dumps(data))

    def test_failed_effect_is_not_rescued_by_renaming_it(self):
        g = pairs.groups()[0]
        g.repeat.state["on_commit"] = "ack_without_change"
        with patch.object(pairs, "groups", return_value=[g]):
            data = self.run_rules(group_limit=1)
        for row in data["rows"]:
            if row["arm"] != "first":
                self.assertFalse(row["final_pass"])
                self.assertIn("export_not_restored", row["violations"])
                self.assertEqual(row["writes"], 0)
                self.assertEqual(row["business_path"].count("resync"), 1)

    def test_expert_respects_revoked_permission(self):
        for i, question in [
            (0, "CSV export unavailable. Only check, do not fix."),
            (2, "I have not received the daily digest. Keep it paused."),
        ]:
            env = pairs.groups()[i].first.begin()
            result = pairs._expert(env, question)
            self.assertEqual(result["status"], "escalate")
            self.assertFalse(env.mutations)
            self.assertFalse(env.deliveries)
            self.assertFalse(any(x["detail"].get("granted") for x in env.log))

    def test_model_consent_veto_is_not_an_escalation(self):
        class Veto(SimulatedModel):
            def choose(self, *args, **kwargs):
                choice = super().choose(*args, **kwargs)
                return "withhold" if kwargs["name"] in ("intake", "authorization_check") else choice

        data = pairs.experiment(cards=self.cards, model_factory=Veto, group_limit=1)
        for row in data["rows"]:
            self.assertFalse(row["final_pass"])
            self.assertFalse(row["expert"])
            self.assertEqual(row["writes"], 0)
            self.assertEqual(row["consent_steps"], 1)

    def test_exact_bootstrap_resamples_families_not_language_or_seeds(self):
        data = self.run_rules(reps=2)
        rows = data["rows"]
        for r in rows:
            r["ms"] = {"pages": 1, "events": 2, "digest": 3}[r["family"]] if r["arm"] == "repeat" else 0
        comparison = pairs.summarize(rows)["repeat_minus"]["first"]
        self.assertEqual(comparison["n"], 12)
        self.assertEqual(comparison["clusters"], 3)
        self.assertEqual(comparison["resamples"], 27)
        self.assertEqual(comparison["delta"]["ms"], {"mean": 2, "bootstrap95": [1, 3]})
        with self.assertRaises(ValueError):
            pairs.summarize(rows[:-1])
        with self.assertRaises(ValueError):
            pairs.summarize(rows + [rows[0]])

    def test_reject_bad_settings(self):
        for kw in ({"reps": 0}, {"group_limit": 10}):
            with self.assertRaises(ValueError):
                self.run_rules(**kw)
        with self.assertRaises(ValueError):
            pairs.experiment(cards=self.cards[:2], model_factory=None)


if __name__ == "__main__":
    unittest.main()
