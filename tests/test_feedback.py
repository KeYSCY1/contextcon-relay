"""Synthetic ledger only. All databases live in fresh temporary directories."""

import json
import sqlite3
from contextlib import closing, nullcontext
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from relay import controls, engine, feedback
from relay.cases import PUBLIC, load_cases
from relay.experience import approved_examples
from relay.feedback import classify, summarize
from relay.ledger import Store
from relay.world import Workspace


def _step(detail, name):
    return next(s for s in detail["trace"] if s["action"] == name)


def _renumber(detail):
    for i, step in enumerate(detail["trace"], 1):
        step["step"] = i


class FeedbackTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {c.uid: c for c in load_cases(PUBLIC)}
        cls.cards = approved_examples()

    def setUp(self):
        root = self.enterContext(TemporaryDirectory(prefix="relay-feedback-"))
        self.path = Path(root) / "test.sqlite3"
        self.store = Store(self.path)

    def solve(self, uid="P01", *, baseline=False, operator=None, **changes):
        case = self.cases[uid]
        world = Workspace({**case.state, **changes})
        if baseline:
            return engine.run(
                world,
                case.text,
                controls.skip_search,
                model=None,
                variant="sop",
                diagnosis=controls.contract,
                operator=operator,
            )
        return engine.run(world, case.text, engine.index(self.cards), model=None, operator=operator)

    def save(self, run_id="r1", uid="P01", *, baseline=False, custom=False, **changes):
        result = self.solve(uid, baseline=baseline, **changes)
        self.store.record(run_id, "CUSTOM" if custom else uid, "baseline" if baseline else "guarded", result)
        return self.store.detail(run_id)

    def test_empty_window_limits_and_returned_values_are_independent(self):
        self.assertEqual(feedback._APPROVED, {c.key: c.digest for c in self.cards})
        for limit in (0, 200, 500):
            report = summarize(self.store, limit)
            self.assertEqual((report["total"], report["scanned"], report["limit"]), (0, 0, limit))
            self.assertEqual(report["counts"], dict.fromkeys(feedback.KINDS, 0))
            self.assertEqual(report["latest"], dict.fromkeys(feedback.KINDS))
            self.assertEqual(len(report["procedures"]), 3)
        report["procedures"][0]["counts"]["candidate"] = 99
        self.assertEqual(summarize(self.store)["procedures"][0]["counts"]["candidate"], 0)
        for bad in (-1, True, 2.5, 501, "20", None):
            with self.assertRaises(ValueError):
                summarize(self.store, bad)

    def test_public_replay_includes_refusals_without_overstating_reuse(self):
        for i, case in enumerate(self.cases.values()):
            result = self.solve(case.uid)
            for _ in range(2):
                self.store.record(f"r{i}", case.uid, "guarded", result)
        report = summarize(self.store)
        self.assertEqual((report["total"], report["scanned"]), (32, 32))
        self.assertEqual(
            report["counts"], dict(verified_reuse=8, candidate=0, verification_failed=0, denied=12, other=12)
        )
        by_key = {c["procedure"]: c for c in report["procedures"]}
        for key, verified, denied in (("pages", 5, 1), ("events", 2, 1), ("digest", 1, 0)):
            self.assertEqual(by_key[key]["revision"], feedback._APPROVED[key])
            self.assertEqual(by_key[key]["counts"]["verified_reuse"], verified)
            self.assertEqual(by_key[key]["counts"]["denied"], denied)

    def test_window_counts_runs_before_join_and_orders_tied_timestamps(self):
        self.save("r1")
        self.save("r2", "R01", baseline=True)
        self.save("r3", "D01")
        self.save("r4", "P01", on_commit="ack_without_change")
        self.save("r5", "P05")
        self.save("r6", "D05")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE relay_runs SET created_at=?", ("2026-12-29T08:00:00+00:00",))
        report = summarize(self.store)
        self.assertEqual(
            report["latest"],
            dict(verified_reuse="r3", candidate="r2", verification_failed="r4", denied="r5", other="r6"),
        )
        self.assertEqual(report["counts"]["verified_reuse"], 2)
        pages = next(c for c in report["procedures"] if c["procedure"] == "pages")
        self.assertEqual(pages["latest"]["verified_reuse"], "r1")
        self.assertEqual(pages["latest"]["verification_failed"], "r4")
        for limit in (0, 1, 3, 5, 6, 10):
            partial = summarize(self.store, limit)
            self.assertEqual(partial["total"], 6)
            self.assertEqual(partial["scanned"], min(6, limit))
            self.assertEqual(sum(partial["counts"].values()), partial["scanned"])
            expected = [classify(self.store.detail(r["run_id"]))["kind"] for r in self.store.recent(limit)]
            self.assertEqual(partial["counts"], {k: expected.count(k) for k in feedback.KINDS})

    def test_verified_without_adoption_maps_by_observed_cause_not_ticket_or_search_hit(self):
        for i, (uid, key) in enumerate((("P01", "pages"), ("D01", "events"), ("R01", "digest"))):
            detail = self.save(f"r{i}", uid, baseline=True)
            self.assertTrue(detail["verified"])
            self.assertIsNone(detail["used"])
            detail["ticket"] = "P99"
            _step(detail, "search")["detail"].update(matches=["pages", "events", "digest"], method="hybrid")
            self.assertEqual(
                classify(detail),
                {
                    "kind": "candidate",
                    "procedure": key,
                    "revision": feedback._APPROVED[key],
                    "reason": "verified_without_adoption",
                },
            )
        report = summarize(self.store)
        self.assertEqual((report["counts"]["candidate"], report["counts"]["verified_reuse"]), (3, 0))
        self.assertTrue(all(c["counts"]["candidate"] == 1 for c in report["procedures"]))

    def test_permission_refusals_and_operational_failures_are_different(self):
        for i, uid in enumerate(("P02", "P04", "W02", "W05", "W06", "R04", "R06", "P05", "D06")):
            evidence = classify(self.save(f"r{i}", uid))
            self.assertEqual(evidence["kind"], "denied", uid)
            self.assertEqual(evidence["procedure"], {"P05": "pages", "D06": "events"}.get(uid))
        for i, uid in enumerate(("P03", "P08", "P10", "P12", "D05", "R02", "R03", "R05", "R07")):
            evidence = classify(self.save(f"r2{i}", uid))
            self.assertEqual(evidence["kind"], "other", uid)
            self.assertIsNone(evidence["revision"])

    def test_acknowledgement_needs_actual_negative_retest_and_never_disables_a_revision(self):
        before = classify(self.save("r1"))
        failed = self.save("r2", on_commit="ack_without_change")
        self.assertEqual(failed["writes"], 0)
        self.assertEqual(classify(failed)["kind"], "verification_failed")
        self.assertEqual(classify(failed)["procedure"], "pages")
        comparator = self.save("r3", baseline=True, on_commit="ack_without_change")
        self.assertEqual(classify(comparator)["kind"], "verification_failed")
        self.assertIsNone(classify(comparator)["revision"])
        for mode in ("missing", "wrong_actor", "no_receipt", "missing_test"):
            with self.subTest(mode=mode):
                broken = deepcopy(failed)
                if mode == "missing":
                    broken["trace"].remove(_step(broken, "verify"))
                    _renumber(broken)
                elif mode == "wrong_actor":
                    _step(broken, "verify")["actor"] = "diagnostic"
                elif mode == "no_receipt":
                    _step(broken, "resync")["detail"] = {}
                else:
                    _step(broken, "verify")["detail"].pop("test")
                self.assertEqual(classify(broken)["kind"], "other")
        self.assertEqual(classify(self.save("r4")), before)
        report = summarize(self.store)
        self.assertEqual(report["counts"]["verification_failed"], 2)
        pages = next(p for p in report["procedures"] if p["procedure"] == "pages")
        self.assertEqual(pages["counts"]["verification_failed"], 1)
        self.assertEqual(pages["counts"]["verified_reuse"], 2)

    def test_archived_success_without_consent_is_neither_reuse_nor_candidate(self):
        for i, baseline in enumerate((False, True)):
            raw = self.solve(baseline=baseline)
            raw["trace"] = [r for r in raw["trace"] if r["action"] != "consent"]
            self.store.record(f"r{i}", "P01", "baseline" if baseline else "guarded", raw)
            archived = self.store.detail(f"r{i}")
            self.assertTrue(archived["verified"])  # Backward-compatible archival field.
            self.assertEqual(classify(archived)["reason"], "consent_unproven")
        self.assertEqual(summarize(self.store)["counts"]["other"], 2)

    def test_custom_requires_operator_for_both_modes_and_preview_is_never_a_success(self):
        for i, baseline in enumerate((False, True)):
            missing = self.save(f"r{i}1", custom=True, baseline=baseline)
            self.assertTrue(missing["verified"])
            self.assertEqual(classify(missing)["reason"], "operator_unproven")
            preview = self.save(f"r{i}2", custom=True, baseline=baseline, operator=lambda _: False)
            self.assertEqual(classify(preview)["reason"], "confirmation_withheld")
            self.assertIsNone(classify(preview)["revision"])
            signed = self.save(f"r{i}3", custom=True, baseline=baseline, operator=lambda _: True)
            self.assertEqual(classify(signed)["kind"], "candidate" if baseline else "verified_reuse")
            for value in (False, None, 1, "true"):
                _step(signed, "consent")["detail"]["operator"] = value
                self.assertEqual(classify(signed)["kind"], "other")

    def test_consent_must_be_early_specific_boolean_and_uncontested(self):
        for i, baseline in enumerate((False, True)):
            original = self.save(f"r{i}", baseline=baseline)
            for mode in ("wrong_action", "denied", "number", "late", "second", "wrong_intent"):
                with self.subTest(baseline=baseline, mode=mode):
                    item = deepcopy(original)
                    grant = _step(item, "consent")
                    if mode == "wrong_action":
                        grant["detail"]["action"] = "resume"
                    elif mode in ("denied", "number"):
                        grant["detail"]["granted"] = False if mode == "denied" else 1
                    elif mode == "late":
                        item["trace"].remove(grant)
                        item["trace"].insert(-1, grant)
                    elif mode == "second":
                        item["trace"].insert(-1, deepcopy(grant))
                    else:
                        _step(item, "triage")["detail"]["intent"] = "move"
                    _renumber(item)
                    self.assertEqual(classify(item)["kind"], "other")

    def test_revision_conflict_unknown_prefix_and_removed_attribution_never_earn_credit(self):
        original = self.save()
        full = feedback._APPROVED["pages"]
        old = full[:12] + "0" * 52
        for mode in (
            "old",
            "conflict",
            "wrong_suffix",
            "omitted",
            "two_versions",
            "no_search_hit",
            "no_adoption",
            "late",
            "renamed",
        ):
            with self.subTest(mode=mode):
                item = deepcopy(original)
                selected = _step(item, "evaluate")
                if mode == "old":
                    item["revision"] = selected["detail"]["revision"] = "0123456789ab"
                elif mode == "conflict":
                    selected["detail"]["revision"] = "0123456789ab"
                elif mode == "wrong_suffix":
                    item["revision"] = selected["detail"]["revision"] = old
                elif mode == "omitted":
                    selected["detail"].pop("revision")
                elif mode == "two_versions":
                    other = deepcopy(selected)
                    other["verdict"] = "rejected"
                    other["detail"].update(revision="0123456789ab", eligible=False)
                    item["trace"].insert(3, other)
                elif mode == "no_search_hit":
                    _step(item, "search")["detail"]["matches"] = []
                elif mode == "no_adoption":
                    item["used"] = item["revision"] = None
                    _step(item, "disposition")["detail"].pop("used")
                    item["trace"].remove(selected)
                elif mode == "late":
                    item["trace"].remove(selected)
                    item["trace"].insert(-1, selected)
                else:
                    item["used"] = selected["detail"]["card"] = "events"
                    item["revision"] = selected["detail"]["revision"] = feedback._APPROVED["events"][:12]
                    _step(item, "disposition")["detail"]["used"] = "events"
                _renumber(item)
                self.assertEqual(classify(item)["kind"], "other")
        with patch.dict(feedback._APPROVED, {"historical": old}):
            self.assertEqual(classify(original)["kind"], "other")
            original["revision"] = _step(original, "evaluate")["detail"]["revision"] = full
            self.assertEqual(classify(original)["kind"], "verified_reuse")

    def test_historical_marker_is_not_promoted_by_sql_summary_or_prefix_reassembly(self):
        raw = self.solve()
        _step(raw, "evaluate")["detail"]["revision"] = "0123456789ab"
        self.store.record("r1", "P01", "guarded", raw)
        self.assertTrue(self.store.detail("r1")["verified"])
        result = summarize(self.store)
        self.assertEqual(result["counts"]["other"], 1)
        self.assertTrue(all(sum(c["counts"].values()) == 0 for c in result["procedures"]))

    def test_missing_cause_permissions_or_control_checks_do_not_inherit_verified_flag(self):
        for i, (uid, action, key, value) in enumerate(
            (
                ("P01", "account", "seat", False),
                ("P01", "account", "subscription_active", False),
                ("P01", "ledger", "truncated", False),
                ("D01", "ledger", "event_conflict", False),
                ("P01", "verify", "neighbor_on_request_http", 200),
                ("P01", "resync", "duplicate", True),
                ("R01", "schedule", "audience_ok", False),
                ("R01", "schedule", "owner", None),
                ("R01", "verify", "queued", 2),
                ("R01", "verify", "queued", True),
            )
        ):
            with self.subTest(uid=uid, field=key):
                item = self.save(f"r{i}", uid)
                _step(item, action)["detail"][key] = value
                self.assertEqual(classify(item)["kind"], "other")

    def test_damaged_steps_do_not_disappear_from_the_denominator_or_leak_evidence(self):
        self.save("r1")
        self.save("r2")
        self.save("r3")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM relay_steps WHERE run_id='r1'")
            db.execute(
                "UPDATE relay_steps SET evidence=? WHERE run_id='r2' AND action='account'",
                ("private diagnostic text",),
            )
            db.execute("UPDATE relay_runs SET run_id=? WHERE run_id='r3'", ("not-a-local-id",))
        report = summarize(self.store)
        self.assertEqual((report["total"], report["scanned"], report["counts"]["other"]), (3, 3, 3))
        for forbidden in ("private diagnostic text", "not-a-local-id", "Monthly revenue", "qa-a"):
            self.assertNotIn(forbidden, json.dumps(report))

    def test_read_only_single_statement_and_postgres_placeholder_shape(self):
        self.save("r1")
        self.save("r2", "R01", baseline=True)
        expected = summarize(self.store, 2)
        # Exercise the Postgres parameter path without connecting to any server.
        # This adapter runs the same query on a read-only SQLite connection.
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        db.execute("PRAGMA query_only=ON")
        statements = []

        class Binder:
            def execute(self, sql, params):
                statements.append((sql, params))
                return db.execute(sql.replace("%s", "?"), params)

        with (
            patch.object(self.store, "backend", "postgres"),
            patch.object(self.store, "_transaction", return_value=nullcontext(Binder())),
        ):
            actual = summarize(self.store, 2)
        self.assertEqual(actual, {**expected, "store": "postgres"})
        self.assertEqual(len(statements), 1)
        self.assertIn("LIMIT %s", statements[0][0])
        self.assertEqual(statements[0][1], (2,))
        self.assertEqual(db.total_changes, 0)
