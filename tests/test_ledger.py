"""Validation for the on-disk audit ledger. No account, cloud or model required."""

from __future__ import annotations

import copy
import json
import sqlite3
import sys
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from relay.cases import load_cases, scenario
from relay.engine import index, run
from relay.experience import approved_examples
from relay.ledger import LedgerError, Store
from relay.world import Workspace


class LedgerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {case.uid: case for case in load_cases()}
        cls.cards = approved_examples()

    def setUp(self):
        lab = Path(__file__).resolve().parents[1] / ".local" / "sql-lab"
        lab.mkdir(exist_ok=True, parents=True)
        directory = self.enterContext(TemporaryDirectory(dir=lab, prefix="sqlite-test-"))
        self.path = Path(directory) / "fresh" / "test.sqlite3"
        self.store = Store(self.path)
        self.id = uuid.uuid4().hex

    def resolve(self, ticket="P01", **changes):
        case = self.cases[ticket]
        env = Workspace({**case.state, **changes})
        return run(env, case.text, index(self.cards))

    def test_empty_and_limits(self):
        self.assertEqual(self.store.backend, "sqlite")
        self.assertEqual(self.store.recent(), [])
        self.assertEqual(
            self.store.summary(),
            {
                "runs": 0,
                "verified": 0,
                "reused": 0,
                "blocked": 0,
                "escalated": 0,
                "steps": 0,
                "writes": 0,
                "tokens": 0,
                "avg_ms": 0,
                "avg_steps": 0,
                "store": "sqlite",
            },
        )
        self.assertEqual(self.store.detail("missing"), {})
        for invalid in (-1, True, "10", 501):
            with self.assertRaises(ValueError):
                self.store.recent(invalid)

    def test_real_repair_projection_and_reopened_read(self):
        result = self.resolve()
        self.assertEqual(result["status"], "verified_repair")
        result["metrics"].update(input=314, output=18, calls=3, ms=5.32)
        prior = copy.deepcopy(result)
        self.store.record(self.id, "P01", "guarded", result)
        self.assertEqual(prior, result)
        stored = Store(self.path)
        self.assertEqual(stored.recent(0), [])
        (run_row,) = stored.recent(1)
        self.assertNotIn("trace", run_row)
        self.assertTrue(run_row["verified"])
        self.assertEqual(run_row["tokens"], 332)
        self.assertEqual(run_row["calls"], 3)
        self.assertEqual(run_row["backend"], "local")
        self.assertEqual(run_row["mode"], "guarded")
        self.assertEqual(run_row["revision"], next(c.digest[:12] for c in self.cards if c.key == "pages"))
        detail = stored.detail(self.id)
        self.assertEqual(len(detail["trace"]), len(result["trace"]))
        self.assertEqual([e["step"] for e in detail["trace"]], list(range(1, len(result["trace"]) + 1)))
        proof = next(e["detail"] for e in detail["trace"] if e["action"] == "verify")
        self.assertEqual(proof["http"], 200)
        self.assertEqual(proof["unseated_member_http"], 403)
        self.assertEqual(proof["neighbor_own_http"], 200)
        self.assertEqual(proof["requester_on_neighbor_http"], 403)
        self.assertNotIn("csv", detail)
        self.assertNotIn("facts", detail)
        self.assertNotIn("usage", detail)
        self.assertEqual(stored.summary()["tokens"], 332)
        self.assertEqual(stored.summary()["avg_ms"], 5.32)

    def test_delivery_must_be_checked_on_the_next_slot(self):
        result = run(
            Workspace(scenario("schedule")),
            "Please resume our weekly report email schedule for the usual recipients.",
            index(self.cards),
        )
        self.assertEqual(result["status"], "verified_resume")
        self.store.record("run-1", "R01", "guarded", result)
        first = self.store.detail("run-1")
        self.assertTrue(first["verified"])
        consent = next(e for e in first["trace"] if e["action"] == "consent")
        self.assertEqual(consent["verdict"], "accepted")
        self.assertEqual(consent["detail"], {"action": "resume", "granted": True, "method": "lexical"})
        proof = next(e for e in first["trace"] if e["action"] == "verify")
        self.assertEqual(proof["detail"]["queued"], 1)
        for event in result["trace"]:
            if event["action"] == "verify":
                event["detail"]["queued"] = 2
        self.store.record("run-2", "R02", "guarded", result)
        self.assertFalse(self.store.detail("run-2")["verified"])
        self.assertEqual(self.store.summary()["verified"], 1)

    def test_delivery_symptom_alone_does_not_authorize_resumption(self):
        result = run(Workspace(scenario("schedule")), "Our weekly report email stopped", index(self.cards))
        self.store.record("run-3", "CUSTOM", "guarded", result)
        saved = self.store.detail("run-3")
        self.assertEqual(saved["status"], "clarify")
        self.assertEqual(saved["reason"], "confirm_delivery")
        self.assertEqual(saved["writes"], 0)
        self.assertFalse(saved["verified"])

    def test_receipt_does_not_count_as_recovery(self):
        result = self.resolve(on_commit="ack_without_change")
        self.assertEqual(result["reason"], "verification_failed")
        self.store.record(self.id, "P02", "guarded", result)
        row = self.store.detail(self.id)
        self.assertFalse(row["verified"])
        self.assertEqual(self.store.summary()["reused"], 0)
        self.assertEqual(self.store.summary()["escalated"], 1)
        steps = {s["action"]: s for s in row["trace"]}
        self.assertEqual(steps["resync"]["verdict"], "accepted")
        self.assertEqual(steps["verify"]["verdict"], "rejected")

    def test_probe_records_controls_without_creating_a_recovery(self):
        result = self.resolve("D05")
        self.assertEqual(result["status"], "already_healthy")
        self.assertIsNone(result["csv"])
        self.store.record(self.id, "D05", "guarded", result)
        row = self.store.detail(self.id)
        self.assertFalse(row["verified"])
        self.assertEqual(row["writes"], 0)
        probe = next(t for t in row["trace"] if t["action"] == "probe")
        self.assertEqual(probe["actor"], "customer")
        self.assertEqual(probe["verdict"], "accepted")
        self.assertEqual(probe["detail"]["test"], "export_probe")
        self.assertEqual(probe["detail"]["http"], 200)
        self.assertEqual(probe["detail"]["neighbor_on_request_http"], 403)
        self.assertEqual(self.store.summary()["verified"], 0)

    def test_stale_or_incomplete_evidence_cannot_count_as_verified(self):
        result = self.resolve()
        verify = next(e for e in result["trace"] if e["action"] == "verify")
        verify["detail"]["neighbor_on_request_http"] = 200
        self.store.record("r1", "P01", "guarded", result)
        result["trace"].remove(verify)
        self.store.record("r2", "P01", "guarded", result)
        verify["detail"]["neighbor_on_request_http"] = 403
        result["trace"].insert(0, verify)
        self.store.record("r3", "P01", "guarded", result)
        self.assertEqual(self.store.summary()["verified"], 0)

    def test_approval_and_authorization_evidence_are_separate(self):
        result = self.resolve()
        review = next(e for e in result["trace"] if e["action"] == "evaluate")
        review["detail"].pop("revision")
        self.store.record("r1", "P01", "guarded", result)
        self.assertEqual(self.store.summary()["verified"], 1)
        self.assertEqual(self.store.summary()["reused"], 0)
        account = next(e for e in result["trace"] if e["action"] == "account")
        account["detail"]["report_access"] = False
        self.store.record("r2", "P01", "guarded", result)
        self.assertFalse(self.store.detail("r2")["verified"])
        self.assertEqual(self.store.summary()["verified"], 1)

    def test_consent_is_projected_without_preserving_free_text(self):
        for i, reason in enumerate(("read_only", "wrong_target", "confirm_delivery", "confirm_action")):
            with self.subTest(reason=reason):
                result = {
                    "status": "clarify",
                    "reason": reason,
                    "metrics": {},
                    "trace": [
                        {
                            "actor": "intake",
                            "action": "triage",
                            "detail": {"method": "scope", "intent": "clarify"},
                        },
                        {
                            "actor": "intake",
                            "action": "consent",
                            "detail": {
                                "method": "model",
                                "action": "resume",
                                "granted": False,
                                "customer_text": "not recorded",
                            },
                        },
                        {
                            "actor": "intake",
                            "action": "disposition",
                            "detail": {"status": "clarify", "reason": reason},
                        },
                    ],
                }
                run_id = f"r{i}"
                self.store.record(run_id, "CUSTOM", "guarded", result)
                saved = self.store.detail(run_id)
                self.assertEqual(saved["reason"], reason)
                self.assertEqual(saved["status"], "clarify")
                triage, consent, outcome = saved["trace"]
                self.assertEqual(triage["detail"]["method"], "scope")
                self.assertEqual(consent["verdict"], "rejected")
                self.assertEqual(consent["detail"], {"action": "resume", "method": "model", "granted": False})
                self.assertEqual(outcome["detail"]["reason"], reason)
        # Earlier runs lacked a consent event. Keep the evidence test comparable.
        archived = self.resolve()
        archived["trace"] = [e for e in archived["trace"] if e["action"] != "consent"]
        self.store.record("r5", "P01", "guarded", archived)
        self.assertTrue(self.store.detail("r5")["verified"])

    def test_blocked_on_change_and_retrieval_source(self):
        result = self.resolve(on_commit="seat_revoked")
        self.assertEqual(result["status"], "blocked")
        result["backend"] = "snapshot"
        self.store.record(self.id, "W02", "baseline", result)
        row = self.store.detail(self.id)
        self.assertEqual(self.store.summary()["blocked"], 1)
        self.assertEqual(row["backend"], "snapshot")
        self.assertEqual(row["writes"], 0)
        step = next(e for e in row["trace"] if e["action"] == "resync")
        self.assertEqual(step["verdict"], "rejected")
        self.assertEqual(step["detail"]["reason"], "account_changed")

    def test_conflicting_consent_is_recorded_but_never_credited(self):
        for i, conflict in enumerate(("denied", "wrong_action", "too_late")):
            with self.subTest(conflict=conflict):
                result = self.resolve()
                consent = next(e for e in result["trace"] if e["action"] == "consent")
                if conflict == "denied":
                    consent["detail"]["granted"] = False
                elif conflict == "wrong_action":
                    consent["detail"]["action"] = "verify"
                else:
                    result["trace"].remove(consent)
                    result["trace"].append(consent)
                run_id = f"run-{i}"
                self.store.record(run_id, "P01", "guarded", result)
                saved = self.store.detail(run_id)
                self.assertFalse(saved["verified"])
                self.assertEqual(saved["writes"], 1)
        self.assertEqual(self.store.summary()["runs"], 3)
        self.assertEqual(self.store.summary()["reused"], 0)

    def test_allowlist_is_applied_before_insertion(self):
        marker = "hidden@example.invalid"
        result = self.resolve()
        result.update(
            backend=marker,
            status=marker,
            reason=marker,
            used=marker,
            csv=marker,
            usage=[marker],
            message=marker,
            external_id=marker,
        )
        result["facts"]["account"] = marker
        result["metrics"].update(ms=float("nan"), input=marker, output=marker, calls=marker)
        for event in result["trace"]:
            event["actor"] = marker
            event["detail"].update(
                terms=marker,
                trace=marker,
                card=marker,
                matches=[marker],
                revision=marker,
                rejected_by=[marker],
                seat=marker,
                recipients=[marker],
                memory_id=marker,
                secret=marker,
            )
        result["trace"].append({"actor": marker, "action": marker, "detail": {marker: marker}})
        self.store.record(self.id, marker, marker, result)
        detail = self.store.detail(self.id)
        self.assertEqual(detail["ticket"], "CUSTOM")
        self.assertEqual(detail["tokens"], 0)
        self.assertIsNone(detail["revision"])
        self.assertNotIn(marker, json.dumps(detail))
        # Also inspect the physical database. Filtering at display time isn't enough.
        self.assertNotIn(marker.encode(), self.path.read_bytes())
        self.assertNotIn(b"Monthly revenue", self.path.read_bytes())
        self.assertEqual(self.store.detail("' OR 1=1 --"), {})
        with self.assertRaises(ValueError):
            self.store.record(marker, "P01", "guarded", result)

    def test_concurrent_duplicates_commit_one_snapshot(self):
        result = self.resolve()

        def submit(_):
            self.store.record(self.id, "P01", "guarded", result)

        with ThreadPoolExecutor(max_workers=6) as workers:
            list(workers.map(submit, range(18)))
        first = self.store.detail(self.id)
        self.store.record(self.id, "D02", "baseline", self.resolve(seat_assigned=False))
        self.assertEqual(self.store.detail(self.id), first)
        self.assertEqual(len(first["trace"]), len(result["trace"]))
        self.assertEqual(self.store.summary()["runs"], 1)

    def test_step_failure_rolls_back_entire_transaction(self):
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TRIGGER fail_step BEFORE INSERT ON relay_steps
                          WHEN NEW.step=2 BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        db.close()
        result = self.resolve()
        with self.assertRaises(LedgerError):
            self.store.record(self.id, "P01", "guarded", result)
        self.assertEqual(self.store.summary()["runs"], 0)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM relay_steps").fetchone()[0], 0)
            db.execute("DROP TRIGGER fail_step")
        db.close()
        self.store.record(self.id, "P01", "guarded", result)
        self.assertEqual(self.store.summary()["verified"], 1)

    def test_missing_postgres_driver_never_falls_back(self):
        path = self.path.parent / "unexpected.sqlite3"
        with patch.dict(sys.modules, {"psycopg": None}), self.assertRaises(LedgerError):
            Store(path, dsn="mocked-in-memory")
        self.assertFalse(path.exists())
        with self.assertRaises(LedgerError):
            Store(path, dsn="")

    def test_invalid_sqlite_directory_is_redacted(self):
        conflict = self.path.parent / "private-test-name"
        conflict.write_text("directory collision", encoding="utf-8")
        with self.assertRaises(LedgerError) as raised:
            Store(conflict / "ledger.sqlite3")
        self.assertNotIn(str(conflict), str(raised.exception))
        self.assertTrue(raised.exception.__suppress_context__)

    def test_driver_error_does_not_disclose_dsn(self):
        private = "synthetic-hidden-value"

        def rejected(dsn, **kwargs):
            raise RuntimeError(dsn)

        with patch.dict(sys.modules, {"psycopg": SimpleNamespace(connect=rejected)}):
            with self.assertRaises(LedgerError) as raised:
                Store(self.path, dsn=private)
        self.assertNotIn(private, repr(raised.exception))
        self.assertTrue(raised.exception.__suppress_context__)


if __name__ == "__main__":
    unittest.main()
