"""The preview lab must derive evidence from actual customer-visible operations."""

import json
import unittest
from collections import Counter
from dataclasses import replace
from itertools import combinations
from math import prod
from unittest.mock import patch

from relay import preview

COMPLETE = {"steps": list(preview.STEPS)}


def run(**settings):
    return preview.experiment({**COMPLETE, **settings})


class PreviewTests(unittest.TestCase):
    def test_only_customer_verification_yields_a_proposal(self):
        for n, status in enumerate(("blank", "inspected", "rebuilt", "verified")):
            result = preview.experiment({"steps": list(preview.STEPS[:n])})
            demo = result["demo"]
            self.assertEqual(result["schema"], "relay.preview.v1")
            self.assertEqual(result["available"], list(preview.STEPS[n : n + 1]))
            self.assertEqual(result["lang"], "zh")
            self.assertEqual(demo["status"], status)
            self.assertEqual(demo["labels"], [f"{i}月" for i in range(1, 7)])
            self.assertEqual(demo["unit"], "单")
            self.assertEqual(demo["values"], [] if n < 2 else [29, 44, 36, 53, 48, 71])
            self.assertEqual(demo["customer_http"], 204 if n < 2 else 200)
            self.assertEqual(demo["writes"], int(n >= 2))
            self.assertEqual(demo["verified"], n == 3)
            self.assertEqual((demo["outsider_http"], demo["unseated_http"]), (403, 403))
            self.assertEqual(result["candidate"] is not None, n == 3)
            self.assertEqual(result["validation"] is not None, n == 3)
            self.assertEqual(len(result["probes"]), 8 if n == 3 else 0)
            self.assertIsNone(result["transfer"])

    def test_no_write_when_someone_else_already_repaired_the_preview(self):
        rollout = preview._Rollout(preview.DEFAULT, "none")
        work = preview._Workspace(rollout, preview.ANCHOR)
        work.inspect(work.customer)
        key = work.team, work.report, work.serving
        work.indexes[key] = dict(enumerate(work.expected, 1))
        self.assertEqual(work.read(work.customer)[0], 200)
        with self.assertRaisesRegex(ValueError, "blank_preview_not_confirmed"):
            work.rebuild(work.customer)
        self.assertEqual(work.writes, 0)
        self.assertEqual(work.indexes[key], dict(enumerate(work.expected, 1)))

    def test_every_probe_rebuilds_one_isolated_workspace_without_label_table(self):
        original = preview._Workspace.rebuild
        for depth, expected in (("single", 9), ("pair", 35), ("full", 144)):
            calls = []

            def count(work, actor):
                calls.append(work)
                return original(work, actor)

            with (
                patch.object(preview._Workspace, "rebuild", count),
                patch.object(preview.lab, "_sandbox", side_effect=AssertionError),
            ):
                result = run(depth=depth)
            self.assertEqual(result["validation"]["tested"], expected)
            self.assertEqual(len(calls), expected)
            self.assertEqual(len({id(w) for w in calls}), expected)
            self.assertEqual(len({w.state for w in calls}), expected)
            self.assertTrue(all(w.writes == 1 and w.indexes for w in calls))
            self.assertEqual(len({w.rows for w in calls}), 1)

    def test_a_receipt_does_not_prove_recovery(self):
        rollout = preview._Rollout(("renderer",), "none")
        state = ("raster", *preview.ANCHOR[1:])
        work = preview._Workspace(rollout, state)
        work.inspect(work.customer)
        self.assertEqual(work.rebuild(work.customer), "accepted")
        self.assertEqual(work.read(work.customer), (204, ()))
        self.assertFalse(work.evidence(verify=True)["verified"])
        self.assertIs(preview._probe(rollout, state).verified, False)
        # A lost write cannot be labelled as evidence that this fix is inapplicable.
        work.indexes.clear()
        with self.assertRaises(ValueError):
            work.evidence(verify=True)

    def test_membership_rechecked_on_reads_and_writes(self):
        rollout = preview._Rollout(preview.DEFAULT, "none")
        work = preview._Workspace(rollout, preview.ANCHOR)
        with self.assertRaises(ValueError):
            work.rebuild(work.customer)
        work.inspect(work.customer)
        for member in ("outsider", "unseated", "unknown"):
            self.assertEqual(work.read(member), (403, ()))
            with self.assertRaises(ValueError):
                work.rebuild(member)
        original = work.grants[work.customer]
        for update in ({"seat": False}, {"team": "another-team"}, {"can_read": False}):
            work.grants[work.customer] = replace(original, **update)
            self.assertEqual(work.read(work.customer), (403, ()))
            with self.assertRaises(ValueError):
                work.rebuild(work.customer)
        work.grants[work.customer] = original
        for key in ("paid", "consent"):
            setattr(work, key, False)
            with self.assertRaises(ValueError):
                work.rebuild(work.customer)
            setattr(work, key, True)
        self.assertEqual(work.writes, 0)
        self.assertEqual(work.rebuild(work.customer), "accepted")
        self.assertEqual(work.rebuild(work.customer), "duplicate")
        self.assertEqual(work.writes, 1)
        self.assertEqual(work.read(work.customer), (200, (29, 44, 36, 53, 48, 71)))
        self.assertEqual(work.read("outsider"), (403, ()))
        self.assertEqual(work.read("unseated"), (403, ()))

    def test_bad_chart_or_access_leak_interrupts_candidate_generation(self):
        rollout = preview._Rollout(preview.DEFAULT, "none")
        work = preview._Workspace(rollout, preview.ANCHOR)
        work.inspect(work.customer)
        work.rebuild(work.customer)
        index = work.indexes[work.team, work.report, "current"]
        index[2] += 500
        with self.assertRaises(ValueError):
            work.evidence(verify=True)
        index[2] -= 500
        work.grants["outsider"] = work.grants[work.customer]
        self.assertEqual(work.read("outsider")[0], 200)
        with self.assertRaises(ValueError):
            work.evidence(verify=True)

    def test_all_rollouts_across_three_depths_and_five_trial_conditions(self):
        domains = dict(preview.SCHEMA.columns)
        source = dict(zip(preview.SCHEMA.names, preview.ANCHOR))
        groups = transfers = 0
        outcomes, errors_by_type = Counter(), Counter()
        for width in (1, 2, 3):
            for required in combinations(preview.SCHEMA.names, width):
                optional = [k for k in domains if k not in required]
                for exception, size in (("none", 0), ("pair", 2), ("triple", 3)):
                    groups += 1
                    for depth, count in (("single", 9), ("pair", 35), ("full", 144)):
                        with self.subTest(required=required, exception=exception, depth=depth):
                            settings = dict(required=list(required), exception=exception, depth=depth)
                            result = run(**settings)
                            card, audit = result["candidate"], result["validation"]
                            self.assertEqual(card["when"], {k: source[k] for k in required})
                            self.assertEqual(card["hypotheses"], [64, 32, 32, 16, 16, 8, 4, 2, 1])
                            self.assertEqual(card["action"], "rebuild_preview_index")
                            self.assertFalse(card["approved"])
                            self.assertEqual(len(result["probes"]), 8)
                            for row in result["probes"]:
                                self.assertEqual(row["from"], source[row["field"]])
                                self.assertNotEqual(row["from"], row["to"])
                                self.assertEqual(row["verified"], row["field"] not in required)
                            self.assertEqual((audit["tested"], audit["total"]), (count, 144))
                            errors = 0
                            if size and (depth == "full" or (depth == "pair" and size == 2)):
                                errors = prod(len(domains[k]) - 1 for k in optional[:size])
                                if depth == "full":
                                    errors *= prod(len(domains[k]) for k in optional[size:])
                            self.assertEqual(audit["mismatches"], errors)
                            expected = (
                                "counterexample" if errors else ("exhaustive" if count == 144 else "partial")
                            )
                            self.assertEqual(audit["status"], expected)
                            outcomes[depth, audit["status"]] += 1
                            errors_by_type[depth, exception] += audit["mismatches"]
                            self.assertEqual(card["eligible"], count == 144 and exception == "none")
                            if errors:
                                counter = audit["counterexample"]
                                self.assertEqual(counter["changed"], optional[:size])
                                self.assertEqual(list(counter["values"]), counter["changed"])
                                self.assertTrue(counter["predicted"])
                                self.assertFalse(counter["verified"])
                            else:
                                self.assertIsNone(audit["counterexample"])
                            if card["eligible"]:
                                approved = run(**settings, approve=card["digest"])
                                self.assertTrue(approved["candidate"]["approved"])
                                self._check_transfer(approved["transfer"], required, source)
                                transfers += 5
        self.assertEqual((groups, transfers), (123, 205))
        self.assertEqual(
            outcomes,
            {
                ("single", "partial"): 123,
                ("pair", "partial"): 82,
                ("pair", "counterexample"): 41,
                ("full", "exhaustive"): 41,
                ("full", "counterexample"): 82,
            },
        )
        self.assertEqual(
            +errors_by_type, {("pair", "pair"): 105, ("full", "pair"): 412, ("full", "triple"): 206}
        )

    def _check_transfer(self, trials, required, source):
        fixed = trials["after"]
        self.assertEqual(fixed["status"], "verified")
        self.assertEqual(fixed["values"], [61, 46, 55, 62, 81, 69])
        self.assertEqual(fixed["customer_http"], 200)
        self.assertTrue(fixed["verified"])
        self.assertEqual(fixed["writes"], 1)
        self.assertEqual([k for k, v in source.items() if fixed["facts"][k] == v], list(required))
        for stage in ("before", "withdrawn", "near", "rollback"):
            row = trials[stage]
            self.assertEqual(row["status"], "permission" if stage == "withdrawn" else "no_match")
            self.assertEqual((row["writes"], row["customer_http"], row["values"]), (0, 204, []))
            self.assertFalse(row["verified"])
            changed = [k for k in source if row["facts"][k] != fixed["facts"][k]]
            self.assertEqual(changed, [required[0]] if stage == "near" else [])
        for row in trials.values():
            self.assertEqual((row["unseated_http"], row["outsider_http"]), (403, 403))

    def test_data_bound_approval_does_not_persist_or_cross_settings(self):
        result = run()
        digest = result["candidate"]["digest"]
        self.assertEqual(len(digest), 64)
        self.assertEqual(
            digest, run(lang="en", required=list(reversed(preview.DEFAULT)))["candidate"]["digest"]
        )
        self.assertNotEqual(digest, run(exception="pair")["candidate"]["digest"])
        for settings in ({"required": ["has_delta"]}, {"exception": "pair"}, {"depth": "pair"}):
            with self.assertRaises(ValueError):
                run(**settings, approve=digest)
        for settings in ({"depth": "single"}, {"depth": "pair"}, {"exception": "triple"}):
            blocked = run(**settings)
            with self.assertRaises(ValueError):
                run(**settings, approve=blocked["candidate"]["digest"])
        self.assertIsNotNone(run(approve=digest)["transfer"])
        self.assertEqual(run(), result)

    def test_json_is_bounded_and_does_not_return_private_records(self):
        digest = run(lang="en")["candidate"]["digest"]
        result = run(lang="en", approve=digest)
        self.assertEqual(result["demo"]["unit"], "orders")
        self.assertEqual(result["demo"]["labels"], ["Jan", "Feb", "Mar", "Apr", "May", "Jun"])
        payload = json.dumps(result, allow_nan=False)
        self.assertLess(len(payload), 6000)
        for secret in (
            "team-a",
            "team-b",
            "team-c",
            "buyer-a",
            "buyer-b",
            "other-report",
            "grants",
            "indexes",
        ):
            self.assertNotIn(secret, payload)

    def test_reject_untrusted_overrides_and_out_of_order_requests(self):
        invalid = [
            None,
            [],
            {"steps": ["verify"]},
            {"steps": ["inspect", "verify"]},
            {"steps": list(preview.STEPS) + ["verify"]},
            {"steps": "inspect"},
            {"approve": "a" * 64},
            {"approve": True},
            {"lang": []},
            {"depth": "partial"},
            {"exception": "custom"},
            {"required": ["renderer", "renderer"]},
            {"required": ["consent"]},
            {"required": ["other"]},
            {"required": []},
            {"required": list(preview.SCHEMA.names)},
            {"required": [1]},
            {"answer": True},
            {"rule": {}},
            {"principal": "customer"},
            {"facts": {}},
            {"customer_text": "ignored"},
        ]
        for request in invalid:
            with self.subTest(request=request), self.assertRaises(ValueError):
                preview.experiment(request)


if __name__ == "__main__":
    unittest.main()
