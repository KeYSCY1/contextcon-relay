"""Public, offline tests for the independent induction experiment."""

import json
import unittest
from dataclasses import fields, replace
from itertools import combinations, product

from tools import induction_lab as lab

# Different field names and cardinality from the 41-law experiment.
SCHEMA = lab.Schema(
    "rendition/7",
    (
        ("theme", ("light", "dark", "print")),
        ("incremental", (False, True)),
        ("local_snapshot", (False, True)),
    ),
)
ANCHOR = ("dark", True, False)
STATES = tuple(product(*(d for _, d in SCHEMA.columns)))


def oracle(s):
    return lab.Probe(SCHEMA.revision, lab.ACTION, s, s[1] is True and s[2] is False)


def facts(s=ANCHOR):
    return dict(zip(SCHEMA.names, s))


class LabTests(unittest.TestCase):
    def setUp(self):
        self.witness = oracle(ANCHOR)
        self.rows = lab.collect(SCHEMA, self.witness, oracle)
        self.fit = lab.infer(SCHEMA, self.rows)
        self.rule = self.fit.rule

    def test_runtime_changes_only_by_reviewed_data_and_can_roll_back(self):
        customer = facts(("print", True, False))
        self.assertEqual(self.fit.reason, "identified")
        self.assertEqual(self.rule.when, (("incremental", True), ("local_snapshot", False)))
        self.assertEqual(
            [
                lab.recommend(SCHEMA, customer, lab.ALL_GRANTED, deployed).action
                for deployed in ([], [self.rule], [])
            ],
            [None, lab.ACTION, None],
        )
        record = json.loads(json.dumps(self.rule.record()))
        self.assertEqual(set(record), {"action", "revision", "when", "observed_values"})
        self.assertEqual(record["when"], dict(self.rule.when))
        self.assertEqual(lab.Rule.from_record(SCHEMA, record), self.rule)
        for update in (
            {"revision": "old"},
            {"code": "unknown"},
            {"action": "not_allowed"},
            {"when": {"consent": True}},
            {"observed_values": {}},
        ):
            with self.assertRaises(ValueError):
                lab.Rule.from_record(SCHEMA, {**record, **update})

    def test_walkthrough_is_reversible_and_never_skips_permissions(self):
        demo = lab.walkthrough()
        self.assertEqual(demo["hypotheses_by_prefix"], [64, 32, 32, 16, 16, 8, 4, 2, 1])
        self.assertEqual(demo["record"]["when"], {"renderer": "vector", "staged_manifest": True})
        self.assertEqual(demo["audit"], "exhaustive")
        self.assertEqual(
            [demo[k] for k in ("before", "after", "different_fact", "withdrawn", "rollback")],
            ["no_match", "recommend", "no_match", "permission", "no_match"],
        )

    def test_all_nonempty_laws_and_witness_values_in_a_different_vocabulary(self):
        for witness in STATES:
            for size in (1, 2, 3):
                for keys in combinations(range(3), size):

                    def observed(state):
                        same = all(state[i] == witness[i] for i in keys)
                        return lab.Probe(SCHEMA.revision, lab.ACTION, state, same)

                    rows = lab.collect(SCHEMA, observed(witness), observed)
                    fit = lab.infer(SCHEMA, rows)
                    expected = tuple((SCHEMA.names[i], witness[i]) for i in keys)
                    self.assertEqual(fit.rule.when, expected)
                    self.assertEqual(lab.audit(SCHEMA, fit.rule, map(observed, STATES)), "exhaustive")

    def test_even_a_unique_shortest_explanation_can_be_ambiguous(self):
        # Only the second coordinate changed. Its necessity is established.
        # Nothing yet establishes whether the other two are also necessary.
        rows = [self.witness, oracle(("dark", False, False))]
        candidate = lab.infer(SCHEMA, rows)
        self.assertEqual((candidate.reason, candidate.consistent), ("ambiguous", 4))
        self.assertIsNone(candidate.rule)
        naive = lab.infer(SCHEMA, rows, shortest=True)
        self.assertEqual(naive.rule.when, (("incremental", True),))
        tie = lab.infer(SCHEMA, [self.witness, oracle(("dark", False, True))])
        self.assertEqual((tie.reason, tie.consistent), ("ambiguous", 6))
        self.assertEqual(lab.infer(SCHEMA, [self.witness] * 20).consistent, 8)

    def test_unsupported_phenomena_do_not_become_rules(self):
        row = self.witness
        self.assertEqual(lab.infer(SCHEMA, [row, replace(row, verified=False)]).reason, "contradiction")
        self.assertEqual(lab.infer(SCHEMA, [replace(row, verified=False)]).reason, "missing_witness")
        self.assertEqual(
            lab.infer(SCHEMA, [replace(r, verified=True) for r in self.rows]).reason, "unconditional"
        )
        # Two successful single edits and a failing double edit cannot be expressed.
        double = [
            row,
            replace(row, state=("dark", False, False)),
            replace(row, state=("dark", True, True)),
            oracle(("dark", False, True)),
        ]
        self.assertEqual(lab.infer(SCHEMA, double).reason, "outside_class")

    def test_metadata_and_indeterminate_trials_fail_closed(self):
        for bad in (
            replace(self.rows[1], revision="another"),
            replace(self.rows[1], action="refresh_preview_manifest"),
            replace(self.rows[1], state=("light", 1, False)),
        ):
            self.assertEqual(lab.infer(SCHEMA, [self.witness, bad]).reason, "invalid_observation")

        def timeout(state):
            raise TimeoutError()

        incomplete = lab.collect(SCHEMA, self.witness, timeout)
        self.assertEqual(lab.infer(SCHEMA, incomplete).reason, "inconclusive")
        with self.assertRaises(ValueError):
            lab.collect(SCHEMA, self.witness, lambda s: self.witness)
        with self.assertRaises(ValueError):
            lab.collect(SCHEMA, replace(self.witness, verified=None), oracle)

    def test_support_is_checked_even_for_fields_not_in_minimal_condition(self):
        short = lab.collect(SCHEMA, self.witness, oracle, first_only=True)
        fit = lab.infer(SCHEMA, short)
        self.assertEqual(fit.rule.when, self.rule.when)
        result = lab.recommend(SCHEMA, facts(("print", True, False)), lab.ALL_GRANTED, [fit.rule])
        self.assertEqual(result.reason, "unseen_value")
        for changed in (
            facts(("future", True, False)),
            facts(("dark", 1, False)),
            {**facts(), "other": True},
            {"theme": "dark", "incremental": True},
        ):
            self.assertIsNone(lab.recommend(SCHEMA, changed, lab.ALL_GRANTED, [self.rule]).action)

    def test_conflicting_actions_and_non_removable_guard(self):
        other = replace(self.rule, action="refresh_preview_manifest")
        for rules in ((other, self.rule), (self.rule, other)):
            self.assertEqual(lab.recommend(SCHEMA, facts(), lab.ALL_GRANTED, rules).reason, "action_conflict")
        self.assertEqual(lab.recommend(SCHEMA, facts(), lab.ALL_GRANTED, [self.rule] * 2).action, lab.ACTION)
        for key in fields(lab.Access):
            for value in (False, 1, None):
                access = replace(lab.ALL_GRANTED, **{key.name: value})
                self.assertEqual(lab.recommend(SCHEMA, facts(), access, [self.rule]).reason, "permission")
        updated = replace(SCHEMA, revision="rendition/8")
        self.assertEqual(lab.recommend(updated, facts(), lab.ALL_GRANTED, [self.rule]).reason, "revision")

    def test_forbid_malformed_or_unrestricted_proposals(self):
        for changes in (
            {"when": ()},
            {"when": self.rule.when * 2},
            {"action": "run-code"},
            {"when": (("consent", True),)},
            {"when": (("theme", "future"),)},
            {"support": (("dark",), (1,), (False,))},
        ):
            with self.assertRaises(ValueError):
                replace(self.rule, **changes)
        with self.assertRaises(ValueError):
            lab.Schema("bad", (("consent", (False, True)),))
        with self.assertRaises(ValueError):
            lab.Schema("bad", (("topic", ("one", "one")),))

    def test_no_certificate_from_duplicate_observations(self):
        all_rows = [oracle(s) for s in STATES]
        self.assertEqual(lab.audit(SCHEMA, self.rule, self.rows * 100), "partial")
        self.assertEqual(lab.audit(SCHEMA, self.rule, all_rows), "exhaustive")
        self.assertEqual(lab.audit(SCHEMA, self.rule, [replace(self.witness, verified=None)]), "inconclusive")
        self.assertEqual(
            lab.audit(SCHEMA, self.rule, [replace(self.witness, verified=False)]), "counterexample"
        )

    def test_one_distant_probe_is_a_falsifier_only(self):
        report = lab.extra_challenge()
        self.assertEqual(report["persistent_exception"]["farthest_detected"], 20)
        self.assertEqual(report["isolated_exception"]["farthest_detected"], 0)
        for arm in report.values():
            self.assertEqual(arm["n"], 20)
            self.assertGreater(arm["uniform_expected_detected"], 0)

    def test_public_probe_budget_and_out_of_class_limits(self):
        anchor = lab.STATES[0]
        one = set(lab.PREVIEW.alternatives(anchor, 1))
        two = set(lab.PREVIEW.alternatives(anchor, 2))
        self.assertEqual((len(one), len(two), len(set(lab.STATES) - one - two - {anchor})), (8, 26, 109))
        result = lab.experiment()
        self.assertEqual((result["configurations"], result["held_out"]), (41, 5207))
        self.assertEqual((result["eligible"], result["ineligible"]), (767, 4440))
        self.assertEqual(
            result["checks"],
            {"boundary_n": 1025, "boundary_pass": 1025, "uncertainty_n": 164, "uncertainty_pass": 164},
        )
        for m in result["methods"].values():
            self.assertEqual(m["correct_suggestions"] + m["missed"], result["eligible"])
        learned = result["methods"]["active_unique"]
        self.assertEqual((learned["exact"], learned["wrong_suggestions"], learned["missed"]), (41, 0, 0))
        self.assertGreater(result["methods"]["passive_shortest"]["wrong_suggestions"], 0)
        self.assertEqual(result["methods"]["passive_unique"]["wrong_suggestions"], 0)
        for order in ("2", "3"):
            stats = result["hidden_interactions"][order]
            self.assertEqual(stats["wrong_after_singles"], 10)
            self.assertEqual(stats["wrong_after_pairs"], 0 if order == "2" else 10)
            self.assertEqual(stats["wrong_after_all"], 0)


if __name__ == "__main__":
    unittest.main()
