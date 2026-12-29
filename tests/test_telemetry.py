"""Offline tests of telemetry projection using only public synthetic fixtures."""

from __future__ import annotations

import copy
import json
import unittest

from relay.cases import load_cases
from relay.engine import index, run
from relay.experience import approved_examples
from relay.meko import MekoError
from relay.pairs import _expert
from relay.telemetry import build_message, message_receipt
from relay.world import Workspace

PRIVATE = "omitted@example.invalid"


def event(result, action):
    return next(e for e in result["trace"] if e["action"] == action)


def renumber(result):
    for n, e in enumerate(result["trace"], 1):
        e["step"] = n


class ProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {c.uid: c for c in load_cases()}
        cls.cards = approved_examples()
        cls.approved = {"hidden-" + c.key: c.digest for c in cls.cards}
        cls.digests = {c.key: c.digest for c in cls.cards}

    def ticket(self, uid="P01", **changes):
        case = self.cases[uid]
        return run(Workspace({**case.state, **changes}), case.text, index(self.cards))

    def handoff(self, uid="P01"):
        case = self.cases[uid]
        env = case.begin()
        auto = run(env, case.text, index([]))
        self.assertEqual(auto["status"], "escalate")
        resolution = _expert(env, case.text)
        return {**auto, "trace": env.log}, resolution

    def invalid(self, result, **kwargs):
        with self.assertRaises(MekoError) as raised:
            build_message(result, **kwargs)
        self.assertEqual(raised.exception.code, "invalid_trace")
        self.assertNotIn(PRIVATE, str(raised.exception))

    def test_public_auto_runs_and_real_scripted_branches(self):
        self.assertEqual(len(self.cases), 32)
        for variant, pool in (
            ("guarded", self.cards),
            ("batch", self.cards),
            ("guarded", []),
            ("compact", self.cards),
            ("sop", []),
        ):
            finder = index(pool)
            for case in self.cases.values():
                with self.subTest(ticket=case.uid, variant=variant, cards=len(pool)):
                    env = case.begin()
                    result = run(env, case.text, finder, variant=variant)
                    auto = build_message(result, approved=self.approved)
                    self.assertEqual(auto["metadata"]["outcome"], result["status"])
                    self.assertEqual(auto["plan"], [e["action"] for e in env.log])
                    if result["status"] == "escalate":
                        expert = _expert(env, case.text)
                        full = {**result, "trace": env.log}
                        followup = build_message(full, expert=expert, approved=self.approved)
                        self.assertEqual(followup["metadata"]["outcome"], expert["status"])
                        self.assertEqual(build_message(full), auto)

    def test_approved_versions_and_retest_types(self):
        for uid, key, test in (
            ("P01", "pages", "original_export"),
            ("D01", "events", "original_export"),
            ("R01", "digest", "next_sandbox_slot"),
        ):
            result = self.ticket(uid)
            original = copy.deepcopy(result)
            data = build_message(result, approved=self.approved)
            self.assertEqual(result, original)
            self.assertEqual(set(data), {"input", "output", "metadata", "plan"})
            self.assertEqual(
                data["metadata"],
                {
                    "sandbox": True,
                    "phase": "auto",
                    "source": "local",
                    "procedure": key,
                    "revision": self.digests[key][:12],
                    "outcome": result["status"],
                    "reason": result["reason"],
                    "retest": test,
                },
            )
            self.assertNotIn(self.digests[key], json.dumps(data))
            self.assertNotIn("hidden-", json.dumps(data))

    def test_source_allowlist_including_pair_reader_without_method(self):
        for backend, method in (
            ("meko", "context_search"),
            ("meko", "knowledgebase_search"),
            ("meko", None),
            ("snapshot", "hybrid"),
            ("local", "bm25"),
        ):
            result = self.ticket()
            search = event(result, "search")["detail"]
            search["backend"] = backend
            if method is None:
                search.pop("method")
            else:
                search["method"] = method
            self.assertEqual(build_message(result)["metadata"]["source"], backend)
        result = self.ticket()
        result["backend"] = "meko"
        self.invalid(result)
        search = event(result, "search")["detail"]
        search["backend"] = "meko"
        self.invalid(result)  # Local hybrid search cannot be relabelled as a cloud lookup.

    def test_raw_data_and_unknown_fields_are_never_serialized(self):
        result = self.ticket()
        expected = build_message(result)
        result.update(
            question=PRIVATE,
            csv=PRIVATE,
            usage=[PRIVATE],
            facts={"raw": PRIVATE},
            plan=[PRIVATE],
            metadata={"internal": PRIVATE},
            trace_id=PRIVATE,
        )
        for e in result["trace"]:
            e["detail"].update(terms=PRIVATE, contacts=[PRIVATE], memory_id=PRIVATE, raw=PRIVATE)
            e["secret"] = PRIVATE
        projected = build_message(result, approved={PRIVATE: self.digests["pages"]})
        self.assertEqual(projected, expected)
        self.assertNotIn(PRIVATE, json.dumps(projected))
        self.assertNotIn("Monthly revenue", json.dumps(projected))

    def test_injected_categories_and_usage_fail_closed(self):
        for field in ("status", "used", "reason"):
            result = self.ticket()
            result[field] = event(result, "disposition")["detail"][field] = PRIVATE
            self.invalid(result)
        for action, field in (
            ("triage", "intent"),
            ("search", "backend"),
            ("search", "method"),
            ("evaluate", "revision"),
            ("consent", "action"),
            ("verify", "test"),
        ):
            result = self.ticket()
            event(result, action)["detail"][field] = PRIVATE
            self.invalid(result)
        for field, value in (("calls", True), ("input", -1), ("output", 1_000_001), ("writes", True)):
            result = self.ticket()
            result["metrics"][field] = value
            self.invalid(result)
        for field in ("action", "actor", "step"):
            result = self.ticket()
            result["trace"][2][field] = PRIVATE
            self.invalid(result)

    def test_malformed_input_is_redacted(self):
        for result in (None, {}, {"trace": []}, {"trace": [PRIVATE] * 4}, {"trace": [{}] * 49}):
            self.invalid(result)

    def test_claimed_version_requires_exact_registration_and_correct_visible_card(self):
        result = self.ticket()
        self.invalid(result, approved={})
        self.invalid(result, approved={"private": self.digests["pages"][:12] + "0" * 52})
        event(result, "search")["detail"]["matches"] = ["events"]
        self.invalid(result)
        # Even another legitimate version cannot justify the wrong connector.
        result["used"] = event(result, "disposition")["detail"]["used"] = "events"
        event(result, "evaluate")["detail"].update(card="events", revision=self.digests["events"][:12])
        self.invalid(result, approved=self.approved)

    def test_ineligible_or_late_card_cannot_get_credit(self):
        for change in ({"eligible": False}, {"rejected_by": ["seat"]}, {"revision": "deadbeef1234"}):
            result = self.ticket()
            event(result, "evaluate")["detail"].update(change)
            self.invalid(result)
        result = self.ticket()
        evaluation = event(result, "evaluate")
        result["trace"].remove(evaluation)
        result["trace"].insert(-2, evaluation)
        renumber(result)
        self.invalid(result)

    def test_false_success_with_missing_consent_or_missing_original_retest(self):
        for action in ("consent", "account", "ledger", "resync", "verify"):
            result = self.ticket()
            result["trace"].remove(event(result, action))
            renumber(result)
            self.invalid(result)
        for action, change in (
            ("consent", {"operator": False}),
            ("consent", {"granted": False}),
            ("account", {"seat": False}),
            ("account", {"scope": "different"}),
            ("ledger", {"active_csv": False}),
            ("ledger", {"source": "timeout"}),
            ("resync", {"receipt": "blocked"}),
            ("resync", {"duplicate": True}),
            ("verify", {"verified": False}),
            ("verify", {"test": "export_probe"}),
            ("verify", {"http": 403}),
            ("verify", {"unseated_member_http": 200}),
            ("verify", {"neighbor_on_request_http": 200}),
        ):
            result = self.ticket()
            event(result, action)["detail"].update(change)
            self.invalid(result)
        result = self.ticket()
        result["metrics"]["writes"] = 0
        self.invalid(result)

    def test_delivery_requires_one_next_slot_and_authorized_recipient_scope(self):
        for action, change in (
            ("schedule", {"audience_ok": False}),
            ("schedule", {"sent": True}),
            ("schedule", {"owner": False}),
            ("schedule", {"slot": "2026-01-01"}),
            ("verify", {"queued": True}),
            ("verify", {"queued": 2}),
            ("verify", {"clock_utc": "2027-01-01T00:00:00Z"}),
        ):
            result = self.ticket("R01")
            event(result, action)["detail"].update(change)
            self.invalid(result)

    def test_probe_and_acknowledgement_are_not_repairs(self):
        result = self.ticket("D05")
        meta = build_message(result)["metadata"]
        self.assertEqual(
            (meta["outcome"], meta["retest"], meta["procedure"]), ("already_healthy", "export_probe", "none")
        )
        event(result, "probe")["detail"]["neighbor_own_http"] = 403
        self.invalid(result)
        result = self.ticket("D05")
        event(result, "account")["detail"]["seat"] = False
        self.invalid(result)
        result = self.ticket(on_commit="ack_without_change")
        meta = build_message(result)["metadata"]
        self.assertEqual(
            (meta["outcome"], meta["reason"], meta["retest"]), ("escalate", "verification_failed", "failed")
        )
        event(result, "disposition")["detail"].update(status="verified_repair", reason="exported")
        result.update(status="verified_repair", reason="exported")
        self.invalid(result)

    def test_valid_categories_cannot_be_recombined_into_contradictory_feedback(self):
        result = self.ticket("P02")
        result["reason"] = event(result, "disposition")["detail"]["reason"] = "exported"
        self.invalid(result)
        result = self.ticket("P05")
        result.update(status="escalate", reason="verification_failed")
        event(result, "disposition")["detail"].update(status="escalate", reason="verification_failed")
        self.invalid(result)

    def test_operator_veto_does_not_claim_a_verified_reuse(self):
        case = self.cases["P01"]
        result = run(case.begin(), case.text, index(self.cards), operator=lambda action: False)
        row = build_message(result)["metadata"]
        self.assertEqual(
            (row["outcome"], row["procedure"], row["revision"], row["retest"]),
            ("clarify", "none", "none", "none"),
        )

    def test_scripted_followup_never_replaces_automatic_escalation(self):
        result, expert = self.handoff()
        before = copy.deepcopy(result)
        auto = build_message(result)
        followup = build_message(result, expert=expert)
        self.assertEqual(result, before)
        self.assertEqual(auto["metadata"]["outcome"], "escalate")
        self.assertNotIn("expert_assess", auto["plan"])
        self.assertEqual(
            followup["metadata"],
            {
                "outcome": "verified_repair",
                "reason": "exported",
                "sandbox": True,
                "phase": "script_expert",
                "source": "none",
                "procedure": "none",
                "revision": "none",
                "retest": "original_export",
            },
        )
        self.assertEqual(
            followup["plan"],
            ["expert_assess", "account", "consent", "ledger", "resync", "verify", "expert_disposition"],
        )
        self.assertNotIn("Monthly revenue", json.dumps(followup))
        self.assertNotIn("token", json.dumps(followup))
        self.assertIn("Scripted", followup["output"])

    def test_expert_cannot_borrow_auto_evidence_or_claim_another_outcome(self):
        result, expert = self.handoff()
        self.invalid(result, expert={**expert, "status": "verified_resume"})
        self.invalid(result, expert={**expert, "used": "pages"})
        self.invalid(self.ticket(), expert=expert)
        result["trace"].remove(
            next(e for e in result["trace"] if e["actor"] == "script_expert" and e["action"] == "ledger")
        )
        renumber(result)
        self.invalid(result, expert=expert)

    def test_scripted_unresolved_stays_unresolved(self):
        result, expert = self.handoff("P10")
        row = build_message(result, expert=expert)["metadata"]
        self.assertEqual(
            (row["phase"], row["outcome"], row["reason"], row["retest"]),
            ("script_expert", "escalate", "unresolved", "none"),
        )


class ReceiptTests(unittest.TestCase):
    def test_saved_does_not_imply_indexing_or_extraction(self):
        self.assertEqual(
            message_receipt({"message_id": PRIVATE, "full_reply": PRIVATE}),
            {"saved": True, "indexing": "unknown", "extraction": "unknown"},
        )

    def test_only_documented_explicit_skips_are_claimed(self):
        for index_skip in (False, True):
            for extract_skip in (False, True):
                record = {"message_id": PRIVATE, "memory_extraction_quota": {"details": PRIVATE}}
                if index_skip:
                    record["conversation_search_skipped"] = "quota_exceeded"
                if extract_skip:
                    record["memory_extraction_skipped"] = "quota_exceeded"
                self.assertEqual(
                    message_receipt(record),
                    {
                        "saved": True,
                        "indexing": "skipped" if index_skip else "unknown",
                        "extraction": "skipped" if extract_skip else "unknown",
                    },
                )

    def test_malformed_receipts_and_unrecognized_values_stay_unknown(self):
        for record in (
            None,
            [],
            {},
            {"message_id": 1},
            {"message_id": "  "},
            {"message_id": PRIVATE, "error": PRIVATE},
            {"message_id": PRIVATE, "status": "failed"},
            {"conversation_search_skipped": True, "memory_extraction_skipped": PRIVATE},
        ):
            self.assertEqual(
                message_receipt(record), {"saved": False, "indexing": "unknown", "extraction": "unknown"}
            )


if __name__ == "__main__":
    unittest.main()
