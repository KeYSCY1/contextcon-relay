"""Changed conditions, withheld cells, application effects and record boundaries."""

import json
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from itertools import combinations
from unittest import TestCase
from unittest.mock import patch

from relay import preview as app
from relay import refinement as ref
from tools import induction_lab as lab
from tools import refinement_trial as trial


class RefinedLearning(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.product = app._Rollout(app.DEFAULT, "triple")
        cls.train, cls.held = ref.partition(app.ANCHOR)
        cls.rows = [app._probe(cls.product, s) for s in cls.train]
        cls.checks = [app._probe(cls.product, s) for s in cls.held]
        cls.rule = ref.infer(app.ANCHOR, cls.rows)
        cls.evidence = ref.review(cls.rule, cls.rows + cls.checks)

    def test_fixed_split_covers_each_state_exactly_once(self):
        self.assertEqual((len(self.train), len(self.held)), (79, 65))
        self.assertTrue(set(self.train).isdisjoint(self.held))
        self.assertEqual(set(self.train + self.held), set(lab.STATES))
        self.assertTrue(all(len(app._changed(s)) <= 3 for s in self.train))
        self.assertTrue(all(len(app._changed(s)) > 3 for s in self.held))
        self.assertEqual(Counter(k for k, _ in trial.versions()), trial.COUNTS)

    def test_exception_is_inferred_from_only_disposable_customer_checks(self):
        self.assertEqual(self.rule.exceptions, (("compression", "has_delta", "cold_partition"),))
        self.assertEqual(dict(self.rule.rule.when), {"renderer": "vector", "staged_manifest": True})
        self.assertEqual(self.evidence.base_wrong, 4)
        self.assertEqual(self.evidence.useful, 20)
        self.assertEqual(self.evidence.held_positive, 0)
        self.assertTrue(self.evidence.eligible)
        self.assertEqual(ref.infer(app.ANCHOR, reversed(self.rows)), self.rule)
        with patch.object(app, "_probe", wraps=app._probe) as probe:
            with patch.object(ref, "infer", wraps=ref.infer) as infer:
                self.assertEqual(app.learn(self.product), self.evidence)
            self.assertEqual([c.args[1] for c in probe.call_args_list], list(self.train + self.held))
            self.assertEqual(infer.call_args.args[1], self.rows)
            self.assertEqual(infer.call_count, 1)

    def test_revised_ui_binds_the_exact_same_observations_and_withholds_all_65_labels(self):
        request = dict(
            steps=list(app.STEPS), required=["staged_manifest"], exception="triple", depth="full", refine=True
        )
        product = app._Rollout(("staged_manifest",), "triple")
        expected = app.learn(product)
        with patch.object(app, "_probe", wraps=app._probe) as probes:
            with patch.object(ref, "infer", wraps=ref.infer) as learn:
                result = app.experiment(request)
        states = [call.args[1] for call in probes.call_args_list]
        self.assertEqual(Counter(states + [app.ANCHOR]), Counter(lab.STATES))
        self.assertEqual(learn.call_count, 1)
        self.assertEqual([x.state for x in learn.call_args.args[1]], list(self.train))
        self.assertEqual(result["candidate"]["digest"], expected.digest)
        self.assertEqual(result["candidate"]["when"], dict(expected.procedure.rule.when))
        self.assertEqual((expected.base_wrong, expected.useful, expected.held_positive), (16, 56, 8))

    def test_replays_choose_a_single_change_outside_fitting_when_available(self):
        # All 41 valid selections times two fault depths, not just the approved version.
        total = 0
        for width in (1, 2, 3):
            for required in combinations(app.SCHEMA.names, width):
                for mode in ("pair", "triple"):
                    total += 1
                    product = app._Rollout(required, mode)
                    proof = app.learn(product)
                    self.assertTrue(proof.eligible)
                    pair = app.challenge_states(proof.procedure)
                    repair, block = pair
                    changed = [k for k, a, b in zip(app.SCHEMA.names, repair, block) if a != b]
                    self.assertEqual(len(changed), 1)
                    self.assertIn(changed[0], proof.procedure.exceptions[0])
                    result = app.transfer_refined(product, proof.procedure, app.TEXT["en"])
                    self.assertTrue(result["after"]["verified"])
                    self.assertEqual(result["near"]["status"], "exception")
                    self.assertEqual(sum(x["writes"] for x in result.values()), 1)
                    for key, row in result.items():
                        self.assertIs(
                            row["validation_only"], (block if key == "near" else repair) in self.held
                        )
                    if proof.held_positive > 0:
                        self.assertTrue({repair, block}.issubset(self.held))
                    if required == ("staged_manifest",) and mode == "triple":
                        self.assertTrue(all(s["validation_only"] for s in result.values()))
        self.assertEqual(total, 82)

    def test_four_factor_failure_stays_blocked(self):
        # The two products are identical on every learning state.
        simple = app.learn(trial.Product((0, 4), ()))
        hidden = app.learn(trial.Product((0, 4), ((1, 2, 3, 5),)))
        self.assertEqual(simple.procedure, hidden.procedure)
        self.assertNotEqual(simple.digest, hidden.digest)
        self.assertTrue(simple.eligible)
        self.assertFalse(hidden.eligible)
        self.assertGreater(hidden.false_actions, 0)
        self.assertEqual(hidden.missed, 0)

    def test_disjoint_and_overlapping_exceptions(self):
        for a, b in [((1, 3), (2, 5)), ((1, 3), (3, 5)), ((2, 3), (1, 3))]:
            product = trial.Product((0, 4), (a, b))
            proof = app.learn(product)
            self.assertEqual(len(proof.procedure.exceptions), 2)
            self.assertTrue(proof.eligible)
            counts = trial.independent_test(product, proof.procedure)
            self.assertEqual(counts["repaired"] + counts["skipped"], 144)

    def test_partial_duplicate_unknown_and_foreign_observations_are_rejected(self):
        for rows in (self.rows[:-1], self.rows + self.rows[:1], self.rows + self.checks, [], [None]):
            self.assertRaises(ValueError, ref.infer, app.ANCHOR, rows)
        self.assertRaises(ValueError, ref.review, self.rule, self.rows)
        self.assertRaises(ValueError, ref.partition, ("unseen", *app.ANCHOR[1:]))
        for changes in (
            dict(revision="v2"),
            dict(action="other"),
            dict(verified=None),
            dict(verified=1),
            dict(state=("none",)),
        ):
            row = replace(self.rows[-1], **changes)
            self.assertRaises(ValueError, ref.infer, app.ANCHOR, [*self.rows[:-1], row])
        self.assertRaises(
            ValueError, ref.infer, app.ANCHOR, [replace(self.rows[0], verified=False), *self.rows[1:]]
        )

    def test_one_categorical_counterexample_cannot_become_a_general_exclusion(self):
        example = next(
            r
            for r in self.rows
            if not r.verified and len(app._changed(r.state)) == 3 and r.state[0] == "vector" and r.state[4]
        )
        changed = [replace(r, verified=True) if example == r else r for r in self.rows]
        self.assertRaisesRegex(ValueError, "outside_class", ref.infer, app.ANCHOR, changed)

    def test_permission_and_unknown_state_never_authorize_a_write(self):
        facts = dict(zip(app.SCHEMA.names, app.ANCHOR))
        for key in ("consent", "seat", "paid", "same_workspace", "report_access"):
            for denied in (False, 1, None):
                auth = replace(lab.ALL_GRANTED, **{key: denied})
                self.assertIsNone(self.rule.decide(facts, auth).action)
        for other in ({}, {**facts, "seat": True}, {**facts, "renderer": "other"}, {**facts, "has_delta": 1}):
            self.assertIsNone(self.rule.decide(other, lab.ALL_GRANTED).action)

    def test_record_is_data_only_and_limited_to_the_one_supported_action(self):
        record = self.rule.record()
        clone = json.loads(json.dumps(record, sort_keys=True))
        self.assertEqual(ref.Procedure.from_record(clone), self.rule)
        for change in (
            {"action": "anything"},
            {"schema": "other"},
            {"witness": []},
            {"witness": {}},
            {"except_all_changed": [["", None]]},
            {"except_all_changed": [["has_delta"]]},
            {"except_all_changed": [["has_delta", "has_delta"]]},
            {"except_all_changed": [["renderer", "compression"]]},
            {"except_all_changed": [["cold_partition", "has_delta"]]},
            {
                "except_all_changed": [
                    ["compression", "has_delta"],
                    ["compression", "has_delta", "cold_partition"],
                ]
            },
        ):
            self.assertRaises(ValueError, ref.Procedure.from_record, {**clone, **change})
        for k, v in [
            ("action", "refresh_preview_manifest"),
            ("when", {"renderer": "raster"}),
            ("observed_values", {"has_thumbnail": [1]}),
            ("revision", "other"),
        ]:
            altered = deepcopy(clone)
            altered["rule"][k] = v
            self.assertRaises(ValueError, ref.Procedure.from_record, altered)

    def test_ui_revision_cannot_reuse_original_or_unrelated_review(self):
        base = dict(steps=list(app.STEPS), exception="triple", depth="full")
        original = app.experiment(base)
        self.assertFalse(original["candidate"]["eligible"])
        request = {**base, "refine": True}
        improved = app.experiment(request)
        self.assertTrue(improved["candidate"]["eligible"])
        self.assertNotEqual(improved["candidate"]["digest"], original["candidate"]["digest"])
        self.assertIsNone(improved["transfer"])
        confirm = {**request, "approve": improved["candidate"]["digest"]}
        for change in (
            {"depth": "pair"},
            {"refine": "yes"},
            {"steps": []},
            {"exception": "none"},
            {"exception": "pair"},
            {"required": ["compression"]},
            {"refine": False},
            {"approve": original["candidate"]["digest"]},
        ):
            self.assertRaises(ValueError, app.experiment, {**confirm, **change})
        approved = app.experiment(confirm)
        self.assertEqual(approved["transfer"]["near"]["status"], "exception")
        self.assertEqual(approved["transfer"]["withdrawn"]["status"], "permission")
        self.assertEqual(sum(row["writes"] for row in approved["transfer"].values()), 1)
        self.assertTrue(approved["transfer"]["after"]["verified"])
        self.assertIsNone(app.experiment(request)["transfer"])

    def test_each_operator_setting_and_language_can_replay_the_exception(self):
        for required in (
            ["renderer"],
            ["staged_manifest", "has_thumbnail"],
            ["compression", "has_delta", "cold_partition"],
        ):
            for mode in ("pair", "triple"):
                request = dict(
                    required=required, steps=list(app.STEPS), refine=True, depth="full", exception=mode
                )
                for lang in ("zh", "en"):
                    digest = app.experiment(request)["candidate"]["digest"]
                    result = app.experiment({**request, "approve": digest, "lang": lang})
                    self.assertIn("revision", result)
                    self.assertEqual(result["transfer"]["near"]["status"], "exception")
                    self.assertEqual(result["transfer"]["after"]["values"], [61, 46, 55, 62, 81, 69])
                    self.assertNotIn("buyer-b", json.dumps(result))
