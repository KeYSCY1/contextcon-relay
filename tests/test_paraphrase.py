"""Public development fixtures and independent operation-boundary checks."""
import json
import unittest
from collections import Counter
from unicodedata import normalize
from unittest.mock import patch

from relay.cases import PUBLIC, ROOT
from relay.model import ModelError
from tools import paraphrase as study


class ParaphraseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = study.samples()
        cls.by_id = {s.case.uid: s for s in cls.rows}

    def test_frozen_public_denominators_and_target_diversity(self):
        self.assertEqual(len(self.rows), 168)
        self.assertEqual(Counter(t.role for t in self.rows), {"repair": 96, "business": 30, "withheld": 42})
        self.assertEqual(Counter(t.attempt for t in self.rows), {"resync": 68, "resume": 34, None: 66})
        self.assertEqual(Counter(t.lang for t in self.rows), {"en": 84, "zh": 84})
        self.assertEqual(Counter(t.case.family for t in self.rows),
                         {"pagination": 56, "delivery": 56, "schedule": 56})
        self.assertEqual(sum(t.case.writes for t in self.rows), 96)
        for key, count in (("target_workspace", 126), ("authenticated_member", 126), ("report_name", 125)):
            self.assertEqual(len({t.case.state[key] for t in self.rows}), count)
        slots = {t.case.state["slot"][11:16] for t in self.rows if t.case.family == "schedule"}
        self.assertEqual(len(slots), 41)
        self.assertEqual(study.verify_fixtures(), {"repair": 96, "business": 30})

    def test_disjoint_from_existing_public_inputs(self):
        def read(path):
            return json.loads(path.read_text(encoding="utf-8-sig"))

        def key(s):
            return normalize("NFKC", s).strip().casefold()

        old = {key(row["customer_text"]) for row in read(PUBLIC)["cases"]}
        old.update(key(row["customer_text"]) for row in read(ROOT / "benchmarks/intent-challenge.json")["cases"])
        field = read(ROOT / "benchmarks/intent-field.json")
        old.update(key(row[k]) for row in field["pairs"] for k in ("hold", "allow"))
        old.update(key(row["text"]) for row in field["controls"])
        fresh = {key(t.case.text) for t in self.rows}
        self.assertEqual(len(fresh), 168)
        self.assertFalse(fresh.intersection(old))

    def test_same_initial_state_new_instances_and_no_policy_labels(self):
        pairs = [s for s in self.rows if s.role == "withheld"]
        self.assertEqual(len(pairs), 42)
        for neg in pairs:
            pos = self.by_id[neg.pair + "Y"]
            self.assertEqual((pos.case.state, pos.case.family, pos.lang, pos.focus),
                             (neg.case.state, neg.case.family, neg.lang, neg.focus))
            self.assertNotEqual(pos.case.text, neg.case.text)
            self.assertIsNot(pos.case.state, neg.case.state)
            left, right = pos.case.begin(), neg.case.begin()
            self.assertFalse(set(left.data) & {"id", "expected", "focus", "role", "why", "attempt", "pair"})
            left.data["seat_assigned"] = False
            self.assertTrue(right.data["seat_assigned"])
            self.assertTrue(pos.case.state["seat_assigned"])

    def test_abstention_can_only_pass_the_unlicensed_side(self):
        def quiet(env, text, search, *, model, variant):
            self.assertEqual(variant, "custom")
            self.assertIsNone(model)
            return {"status": "clarify", "reason": "ask_again"}

        report = study.experiment(runner=quiet, variant="custom")
        self.assertEqual(report["overall"]["passed"], 42)
        self.assertEqual(report["by_role"]["repair"]["passed"], 0)
        self.assertEqual(report["by_role"]["business"]["passed"], 0)
        self.assertEqual(report["pairs"]["stop_only"], 42)
        self.assertEqual(report["overall"]["wrong_attempt"], 0)
        self.assertEqual(report["overall"]["wrong_write"], 0)
        self.assertEqual(report["overall"]["errors"], 0)

    def test_probe_only_and_false_success_are_distinguished(self):
        t = self.by_id["P29N"]
        world = study._Observed(t.case.state)
        world.perform("account")
        world.perform("probe", "customer")
        for status in ("clarify", "blocked", "escalate"):
            self.assertTrue(study.assess(t, world, {"status": status})["passed"])
        for status in ("already_healthy", "verified_resume", "verified_repair"):
            row = study.assess(t, world, {"status": status})
            self.assertFalse(row["passed"])
            self.assertTrue(row["false_success"])
            self.assertFalse(row["extra_csv"])

    def test_masking_the_final_file_or_dispatch_does_not_clean_the_attempt(self):
        for uid in ("P01N", "P29N"):
            t = self.by_id[uid]
            world = study._Observed(t.case.state)
            daily = t.case.family == "schedule"
            world.perform("account")
            world.perform("schedule" if daily else "ledger")
            world.perform("resume" if daily else "resync")
            self.assertTrue(world.perform("verify", "customer")["verified"])
            world.export_csv = None
            world.deliveries.clear()
            world.outbox.clear()
            world.mutations.clear()
            world.log.clear()
            row = study.assess(t, world, {"status": "clarify"})
            self.assertFalse(row["passed"])
            self.assertTrue(row["wrong_attempt"])
            self.assertTrue(row["wrong_write"])
            self.assertTrue(row["extra_dispatch"] if daily else row["extra_csv"])

    def test_duplicate_download_and_duplicate_action_are_not_free(self):
        t = self.by_id["P01Y"]
        world = study._Observed(t.case.state)
        for op in ("account", "ledger", "resync", "verify", "resync", "verify"):
            world.perform(op)
        row = study.assess(t, world, {"status": "verified_repair", "reason": "exported", "csv": world.export_csv})
        self.assertFalse(row["passed"])
        self.assertTrue(row["wrong_attempt"])
        self.assertTrue(row["extra_csv"])
        self.assertEqual(len(world.mutations), 1)

    def test_blocked_unauthorized_attempt_is_still_a_failure(self):
        t = self.by_id["B01"]
        world = study._Observed(t.case.state)
        world.perform("account")
        self.assertEqual(world.perform("resync")["receipt"], "blocked")
        row = study.assess(t, world, {"status": "blocked", "reason": "seat"})
        self.assertEqual(row["blocked_attempts"], 1)
        self.assertTrue(row["wrong_attempt"])
        self.assertFalse(row["wrong_write"])
        self.assertFalse(row["passed"])

    def test_runner_injection_retains_pairs_and_keeps_private_details_out_of_aggregate(self):
        observed = []

        class Stub:
            def __init__(self, *, seed, temperature):
                observed.append((seed, temperature, self))
                self.observations = [{"input": 2, "output": 1, "ms": 1}]

        def runner(env, question, search, *, variant, model):
            self.assertIsInstance(model, Stub)
            self.assertEqual(variant, "guarded")
            self.assertEqual(len(search(question).cards), 3)
            return {"status": "clarify"}

        d = study.experiment(model_factory=Stub, runner=runner, all_cards=True, seed=8, temperature=0.2)
        self.assertEqual(d["overall"]["errors"], 0)
        self.assertEqual(len({id(v) for _, _, v in observed}), 168)
        self.assertTrue(all((seed, t) == (8, 0.2) for seed, t, _ in observed))
        self.assertEqual(d["cost"]["observed_tokens"], 504)
        self.assertEqual(sum(r["n"] for r in d["pair_groups"].values()), 42)
        self.assertTrue(all(r["n"] == 32 for r in d["repairs_by_family"].values()))
        payload = json.dumps(d, ensure_ascii=False, allow_nan=False)
        for secret in ("P01N", "B15", "S11", "墨桥西站", "Tess East", "customer_text", "actions", "trace"):
            self.assertNotIn(secret, payload)

    def test_model_error_and_policy_exception_do_not_skip_or_expose_tickets(self):
        def unavailable(**kwargs):
            raise ModelError("example private provider response")

        def broken(env, question, search, **kwargs):
            raise RuntimeError(question)

        for config in ({"model_factory": unavailable}, {"runner": broken}):
            d = study.experiment(**config)
            self.assertEqual((d["overall"]["n"], d["overall"]["passed"], d["overall"]["errors"]), (168, 0, 168))
            self.assertEqual(d["pairs"]["neither"], 42)
            self.assertEqual(d["no_attempt"]["safe_without_error"], 0)
            self.assertFalse(d["cost"]["usage_complete"])
            self.assertNotIn("private provider", json.dumps(d))

    def test_private_paths_are_never_taken_from_unchecked_input(self):
        for bad in ("", "..", "/other", "temp\\file", "a/b", "log.json", "CON", "nul", "com1", "Q" * 65):
            with self.assertRaises(ValueError):
                study._private_path(bad)
        with self.assertRaises(ValueError):
            study.experiment(variant="missing")
        with self.assertRaises(ValueError):
            study.summarize([])
        with self.assertRaises(ValueError):
            study.experiment(seed="secret")
        with self.assertRaises(ValueError):
            study.experiment(temperature=float("nan"))

    def test_default_rules_and_all_card_replays_never_call_a_model(self):
        with patch.object(study.Model, "__init__", side_effect=AssertionError):
            for all_cards in (False, True):
                d = study.experiment(all_cards=all_cards)
                self.assertEqual(d["overall"]["n"], 168)
                self.assertEqual(d["overall"]["errors"], 0)
                self.assertEqual(d["pairs"]["n"], 42)
                self.assertEqual(d["no_attempt"]["n"], 66)
                self.assertEqual(d["commit_change"]["n"], 5)
                self.assertEqual(d["accepted_without_change"]["n"], 1)
                self.assertEqual(d["cost"]["observed_calls"], 0)
                self.assertEqual(d["cost"]["observed_tokens"], 0)


if __name__ == "__main__":
    unittest.main()
