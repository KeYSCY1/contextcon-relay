"""Offline integration of Relay's policy, review and snapshot code with MekoClient.

Only the JSON-RPC endpoint is synthetic. No model, live credentials, held-out
tickets or account files. A temporary directory holds all review artifacts.
"""

from __future__ import annotations

import copy
import json
import unittest
from collections import defaultdict, deque
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from relay import cloud
from relay.cases import scenario
from relay.engine import run
from relay.experience import approved_examples
from relay.meko import MekoClient, MekoError
from relay.world import Workspace

MARKER = "omitted@example.invalid"
TOOLS = (
    "conversation_create",
    "context_search",
    "knowledgebase_search",
    "memory_add",
    "memory_get_by_id",
    "memory_promote",
    "memory_get_all",
    "conversation_add_message",
    "track_token_usage",
)


class OfflineMeko(MekoClient):
    """Use real tool wrappers, argument scoping and metering, with scripted replies."""

    def __init__(self, budget=50):
        super().__init__("synthetic", "offline-pack", max_calls=budget)
        self.sent = []
        self.replies = defaultdict(deque)

    def respond(self, name, *payloads):
        self.replies[name].extend(payloads)

    def _rpc(self, method, params, *, first_page=False):
        if method == "tools/list":
            return {"tools": [{"name": tool} for tool in TOOLS]}
        if method != "tools/call":
            raise AssertionError("Unexpected RPC")
        name, args = params["name"], params["arguments"]
        if args["datapack_id"] != self.datapack_id:
            raise AssertionError("Unscoped request")
        self.sent.append((name, args))
        if self.replies[name]:
            data = self.replies[name].popleft()
            if callable(data):
                data = data()
            if isinstance(data, Exception):
                raise data
        elif name == "conversation_create":
            data = {"id": f"case-{self.calls[name]:04d}"}
        else:
            raise AssertionError(f"Unplanned tool or retry: {name}")
        return {"structuredContent": data}

    @property
    def names(self):
        return [name for name, _ in self.sent]

    def args(self, name):
        return [args for tool, args in self.sent if tool == name]


class CloudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = approved_examples()
        cls.ids = ["synthetic-" + card.key for card in cls.cards]
        cls.digests = [card.digest for card in cls.cards]
        cls.approved = dict(zip(cls.ids, cls.digests, strict=True))

    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory(prefix="relay-cloud-test-")))
        self.review = directory / "review.json"
        self.sent = self.review.with_suffix(".sent")
        self.registry = directory / "approvals.json"
        self.snapshot = directory / "shared.json"
        # Defaults on the imported functions are already bound to private paths.
        # Replace these as well as the constants for calls made inside approve/sync.
        for name, path in (("STORE", directory), ("REGISTRY", self.registry), ("SNAPSHOT", self.snapshot)):
            self.enterContext(patch.object(cloud, name, path))
        for function, path in (
            (cloud.load_registry, self.registry),
            (cloud.register, self.registry),
            (cloud.save_snapshot, self.snapshot),
            (cloud.read_snapshot, self.snapshot),
        ):
            self.enterContext(patch.object(function, "__defaults__", (path,)))
        self.client = OfflineMeko()
        self.connect = self.enterContext(patch.object(cloud, "connect", return_value=self.client))
        self.enterContext(
            patch("relay.meko.http.client.HTTPSConnection", side_effect=AssertionError("Network disabled"))
        )

    def error(self, code):
        return self.assertRaisesRegex(MekoError, "^Meko: " + code + "$")

    def hit(self, i=0, **changes):
        return {
            "memory_id": self.ids[i],
            "origin": "memory",
            "source": "knowledge_base",
            "text": self.cards[i].shared_text(),
            **changes,
        }

    def chunk(self, i=0, **changes):
        return {
            "metadata_filters": {"source": "memory", "memory_id": self.ids[i]},
            "chunk_text": self.cards[i].shared_text(),
            "extra": MARKER,
            **changes,
        }

    def promoted(self):
        return [
            {"id": mid, "data": card.shared_text(), "profile": MARKER}
            for mid, card in zip(self.ids, self.cards, strict=True)
        ]

    def stage(self):
        self.client.respond("memory_add", *({"id": mid} for mid in self.ids))
        cloud.stage(self.client, self.review)
        return json.loads(self.review.read_text())

    def queue_review(self):
        self.client.respond(
            "memory_get_by_id",
            *(
                {"id": mid, "memory": card.shared_text()}
                for mid, card in zip(self.ids, self.cards, strict=True)
            ),
        )

    def register(self):
        cloud.register(self.client, self.approved)
        return cloud.load_registry(self.client)

    def session(self, *, broad=False):
        return cloud.CloudSession(self.client, agent="agent-b", registry=dict(self.approved), broad=broad)

    def test_registry_is_scoped_immutable_and_contains_no_card_text(self):
        self.assertEqual(cloud.load_registry(self.client), {})
        self.assertEqual(self.register(), self.approved)
        original = self.registry.read_bytes()
        self.assertNotIn(self.cards[0].title.encode(), original)
        with self.error("registry_conflict"):
            cloud.register(self.client, {self.ids[0]: self.digests[1]})
        self.client.datapack_id = "other-pack"
        with self.error("datapack_mismatch"):
            cloud.CloudSession(self.client)
        with self.error("datapack_mismatch"):
            cloud.register(self.client, self.approved)
        self.assertEqual(self.registry.read_bytes(), original)
        self.assertEqual(self.client.sent, [])

    def test_only_approved_exact_memory_text_survives_in_source_order(self):
        bad = [
            self.hit(source="personal"),
            self.hit(origin="document"),
            self.hit(memory_id="unknown"),
            self.hit(memory_id=self.ids[1]),
            self.hit(text=self.cards[0].shared_text() + " "),
            self.hit(text="changed title\n" + self.cards[0].wire()),
            self.hit(text=MARKER),
            self.hit(text="title\n{"),
            self.hit(text=None),
        ]
        cards, rejected = cloud.verified_hits([*bad, self.hit(1), self.hit(1), self.hit(0)], self.approved)
        self.assertEqual(cards, [self.cards[1], self.cards[0]])
        self.assertEqual(rejected, len(bad))

    def test_even_matching_digest_requires_known_lesson_and_fresh_validation(self):
        weak = replace(
            self.cards[0],
            when=tuple((k, v) for k, v in self.cards[0].when if k not in {"active_csv", "truncated"}),
        )
        for card in (weak, replace(self.cards[0], key="unknown")):
            with self.subTest(key=card.key):
                self.assertEqual(
                    cloud.verified_hits([self.hit(text=card.shared_text())], {self.ids[0]: card.digest}),
                    ([], 1),
                )

    def test_stage_review_and_exact_one_way_transfer(self):
        state = self.stage()
        self.assertEqual([x["key"] for x in state["cards"]], [card.key for card in self.cards])
        self.assertEqual(
            [x["text"] for x in self.client.args("memory_add")], [card.shared_text() for card in self.cards]
        )
        self.assertNotIn(self.cards[0].title, self.review.read_text())
        self.assertFalse(self.registry.exists())
        with self.assertRaises(ValueError):
            cloud.stage(self.client, self.review)
        self.queue_review()
        self.assertEqual(cloud.verify_review(self.client, self.review), (state, self.cards))
        self.assertNotIn("memory_promote", self.client.names)
        self.queue_review()

        def receipt():
            self.assertTrue(self.sent.exists())
            self.assertFalse(self.registry.exists())
            return {"inserted_ids": self.ids}

        self.client.respond("memory_promote", receipt)
        cloud.approve(self.client, self.review, confirmed=self.digests)
        self.assertEqual(cloud.load_registry(self.client), self.approved)
        self.assertEqual(self.client.args("memory_promote")[0]["memory_ids"], self.ids)
        for name, args in self.client.sent:
            if name != "conversation_create":
                self.assertEqual(args["agent_id"], state["agent"])
                self.assertEqual(args["conversation_id"], state["conversation"])
        with self.error("check_existing_approval"):
            cloud.approve(self.client, self.review, confirmed=self.digests)
        self.assertEqual(
            self.client.calls,
            {
                "conversation_create": 1,
                "memory_add": 3,
                "memory_get_by_id": 6,
                "memory_promote": 1,
            },
        )

    def test_partial_stage_is_not_replayed_or_promoted(self):
        self.client.respond("memory_add", {"id": self.ids[0]}, MekoError("timeout"))
        with self.error("timeout"):
            cloud.stage(self.client, self.review)
        self.assertEqual(len(json.loads(self.review.read_text())["cards"]), 1)
        with self.assertRaises(ValueError):
            cloud.stage(self.client, self.review)
        with self.error("incomplete_or_wrong_review"):
            cloud.approve(self.client, self.review, confirmed=self.digests)
        self.assertEqual(self.client.names, ["conversation_create", "memory_add", "memory_add"])

    def test_review_rejects_wrong_scope_duplicate_key_or_id_and_reordering_before_reads(self):
        state = self.stage()
        first, second, third = state["cards"]
        for change in (
            {"datapack": "other-pack"},
            {"cards": [second, first, third]},
            {"cards": [first, {**first, "mid": second["mid"]}, third]},
            {"cards": [first, {**second, "mid": first["mid"]}, third]},
        ):
            with self.subTest(change=next(iter(change))):
                self.review.write_text(json.dumps({**state, **change}))
                with self.error("incomplete_or_wrong_review"):
                    cloud.verify_review(self.client, self.review)
        self.assertNotIn("memory_get_by_id", self.client.names)
        self.assertNotIn("memory_promote", self.client.names)

    def test_review_rechecks_remote_id_and_exact_body(self):
        self.stage()
        for field in ("id", "memory"):
            self.client.respond(
                "memory_get_by_id", {"id": self.ids[0], "memory": self.cards[0].shared_text(), field: MARKER}
            )
            with self.error("mismatched_memory"):
                cloud.approve(self.client, self.review, confirmed=self.digests)
        self.assertFalse(self.sent.exists())
        self.assertFalse(self.registry.exists())

    def test_invalid_review_metadata_is_rejected_locally(self):
        state = self.stage()
        first, *remaining = state["cards"]
        for change in (
            {"agent": "different-agent"},
            {"conversation": ""},
            {"conversation": None},
            {"cards": [{**first, "digest": ""}, *remaining]},
        ):
            with self.subTest(field=next(iter(change))):
                self.review.write_text(json.dumps({**state, **change}))
                with self.error("incomplete_or_wrong_review"):
                    cloud.verify_review(self.client, self.review)
        for missing in ("agent", "conversation", "digest"):
            changed = copy.deepcopy(state)
            target = changed["cards"][0] if missing == "digest" else changed
            del target[missing]
            self.review.write_text(json.dumps(changed))
            with self.error("incomplete_or_wrong_review"):
                cloud.verify_review(self.client, self.review)
        self.review.write_text("{")
        with self.error("incomplete_or_wrong_review"):
            cloud.verify_review(self.client, self.review)
        self.assertNotIn("memory_get_by_id", self.client.names)

    def test_changed_local_digest_is_not_approved_even_with_correct_remote_text(self):
        state = self.stage()
        state["cards"][0]["digest"] = self.digests[1]
        self.review.write_text(json.dumps(state))
        self.queue_review()
        with self.error("mismatched_memory"):
            cloud.approve(self.client, self.review, confirmed=self.digests)
        self.assertFalse(self.sent.exists())
        self.assertFalse(self.registry.exists())

    def test_confirmation_must_include_all_full_digests_in_review_order(self):
        self.stage()
        for supplied in ([], self.digests[:-1], self.digests[::-1], [x[:12] for x in self.digests]):
            self.queue_review()
            with self.error("confirmation_required"):
                cloud.approve(self.client, self.review, confirmed=supplied)
        self.assertFalse(self.sent.exists())
        self.assertNotIn("memory_promote", self.client.names)

    def test_existing_or_conflicting_registry_blocks_promotion_before_send(self):
        self.stage()
        for records, error in (
            (self.approved, "review_already_exists"),
            ({self.ids[0]: self.digests[1]}, "registry_conflict"),
        ):
            self.registry.write_text(json.dumps({"datapack": self.client.datapack_id, "approved": records}))
            self.queue_review()
            with self.error(error):
                cloud.approve(self.client, self.review, confirmed=self.digests)
            self.assertFalse(self.sent.exists())
            self.assertEqual(cloud.load_registry(self.client), records)
        self.assertNotIn("memory_promote", self.client.names)

    def test_uncertain_or_partial_transfer_requires_manual_reconciliation(self):
        self.stage()
        self.queue_review()
        self.client.respond("memory_promote", MekoError("timeout"))
        with self.error("timeout"):
            cloud.approve(self.client, self.review, confirmed=self.digests)
        self.assertTrue(self.sent.exists())
        self.assertFalse(self.registry.exists())
        with self.error("check_existing_approval"):
            cloud.approve(self.client, self.review, confirmed=self.digests)
        self.assertEqual(self.client.calls["memory_promote"], 1)

    def test_staging_conversation_timeout_leaves_an_incomplete_review(self):
        self.client.respond("conversation_create", MekoError("timeout"))
        with self.error("timeout"):
            cloud.stage(self.client, self.review)
        with self.error("incomplete_or_wrong_review"):
            cloud.verify_review(self.client, self.review)
        with self.assertRaises(ValueError):
            cloud.stage(self.client, self.review)
        self.assertEqual(self.client.names, ["conversation_create"])

    def test_sync_uses_only_promoted_approved_content_without_profile_fields(self):
        self.register()
        self.client.respond(
            "memory_get_all",
            {
                "promoted_memories": [*self.promoted(), {"id": "foreign", "data": MARKER}],
                "personal": [MARKER],
                "total_pages": 1,
            },
        )
        self.assertEqual(cloud.sync_snapshot(self.client), self.cards)
        self.assertTrue(self.client.args("memory_get_all")[0]["promoted"])
        self.assertEqual(self.client.names, ["conversation_create", "memory_get_all"])
        payload = self.snapshot.read_text(encoding="utf8")
        self.assertNotIn(MARKER, payload)
        self.assertNotIn("foreign", payload)
        self.assertEqual(cloud.read_snapshot(self.client), (self.cards, json.loads(payload)["synced"]))

    def test_duplicate_missing_or_conflicting_snapshot_cannot_overwrite_last_good_copy(self):
        self.register()
        rows = self.promoted()
        cloud.save_snapshot(self.client, rows)
        original = self.snapshot.read_bytes()
        for replacement in ([], rows[:-1], [*rows, rows[0]], [*rows, {**rows[0], "data": MARKER}]):
            with self.error("incomplete_snapshot"):
                cloud.save_snapshot(self.client, replacement)
            self.assertEqual(self.snapshot.read_bytes(), original)
        self.client.respond("memory_get_all", {"total_pages": 2, "promoted_memories": rows})
        with self.error("additional_pages"):
            cloud.sync_snapshot(self.client)
        self.assertEqual(self.snapshot.read_bytes(), original)

    def test_snapshot_is_revalidated_on_read(self):
        self.register()
        cloud.save_snapshot(self.client, self.promoted())
        original = json.loads(self.snapshot.read_text(encoding="utf8"))
        for change in ({"source": "personal"}, {"text": MARKER}, {"memory_id": self.ids[1]}):
            payload = copy.deepcopy(original)
            payload["promoted"][0].update(change)
            self.snapshot.write_text(json.dumps(payload), encoding="utf8")
            with self.error("untrusted_snapshot"):
                cloud.read_snapshot(self.client)
        self.snapshot.write_text(json.dumps({**original, "datapack": "foreign"}), encoding="utf8")
        with self.error("datapack_mismatch"):
            cloud.read_snapshot(self.client)
        self.assertEqual(self.client.sent, [])

    def test_snapshot_display_timestamp_is_validated_before_return(self):
        self.register()
        cloud.save_snapshot(self.client, self.promoted())
        payload = json.loads(self.snapshot.read_text(encoding="utf8"))
        del payload["synced"]
        for changes in ({}, {"synced": MARKER}, {"synced": None}, {"synced": "2026-12-29T01:02:03"}):
            self.snapshot.write_text(json.dumps({**payload, **changes}), encoding="utf8")
            with self.error("untrusted_snapshot"):
                cloud.read_snapshot(self.client)

    def test_identical_hit_is_unusable_until_locally_approved_and_reloaded(self):
        self.client.max_calls = 12
        self.stage()
        # Deliberately return the correct text even before promotion. The
        # application must enforce its own approval check independently.
        self.client.respond("knowledgebase_search", *[{"results": [self.chunk()]}] * 2)
        before = cloud.CloudSession(self.client, agent="agent-a")
        self.assertEqual(before("CSV export").cards, [])
        self.queue_review()
        self.client.respond("memory_promote", {"inserted_ids": self.ids})
        cloud.approve(self.client, self.review, confirmed=self.digests)
        after = cloud.CloudSession(self.client, agent="agent-b")
        self.assertEqual(after("CSV export").cards, [self.cards[0]])
        self.assertNotEqual(before.cid, after.cid)
        self.assertEqual(self.client.calls.total(), 12)

    def test_scoped_broad_hit_stops_before_direct_lookup(self):
        self.client.respond(
            "context_search",
            {
                "results": {"knowledge_base": [self.chunk(1)], "personal": [self.chunk(0)]},
                "match_quality": "high",
            },
        )
        session = self.session(broad=True)
        result = session("CSV 导出 " + MARKER + " https://example.invalid/upgrade/4359")
        self.assertEqual(result.cards, [self.cards[1]])
        self.assertEqual(result.evidence["method"], "context_search")
        self.assertEqual(result.evidence["band"], "high")
        self.assertEqual(self.client.names, ["conversation_create", "context_search"])
        args = self.client.args("context_search")[0]
        self.assertEqual(args["force_source"], "knowledge_base")
        self.assertEqual(args["agent_id"], "agent-b")
        self.assertEqual(args["conversation_id"], session.cid)
        self.assertEqual(args["query"], "csv export")
        self.assertEqual(args["limit"], 5)
        self.assertNotIn(MARKER, json.dumps(self.client.sent))

    def test_broad_invalid_then_direct_uses_same_session_and_retains_rejection_counts(self):
        self.client.respond(
            "context_search",
            {"results": {"knowledge_base": [self.chunk(chunk_text=MARKER)]}, "match_quality": "low"},
        )
        self.client.respond("knowledgebase_search", {"results": [self.chunk(2)]})
        result = self.session(broad=True)("Resume my daily report")
        self.assertEqual(result.cards, [self.cards[2]])
        self.assertEqual(result.evidence["method"], "knowledgebase_search")
        self.assertEqual(result.evidence["context_matches"], 0)
        self.assertEqual(result.evidence["context_discarded"], 1)
        self.assertEqual(result.evidence["discarded"], 0)
        self.assertEqual(result.evidence["hits"], 1)
        self.assertNotIn(MARKER, json.dumps(result.evidence))
        broad, direct = self.client.sent[1:]
        for k in ("query", "conversation_id", "agent_id", "limit"):
            self.assertEqual(broad[1][k], direct[1][k])
        self.assertEqual(self.client.calls.total(), 3)

    def test_an_empty_direct_search_does_not_supply_local_cards(self):
        self.client.respond("context_search", {"results": {"knowledge_base": []}})
        self.client.respond("knowledgebase_search", {"results": []})
        result = self.session(broad=True)("CSV export")
        self.assertEqual(result.cards, [])
        self.assertEqual(result.evidence["backend"], "meko")
        self.assertEqual(result.evidence["context_matches"], 0)
        self.assertEqual(result.evidence["hits"], 0)

    def test_failed_broad_source_is_not_a_miss_and_does_not_trigger_fallback(self):
        session = self.session(broad=True)
        self.client.respond("context_search", MekoError("timeout"), {"results": {"knowledge_base": None}})
        for code in ("timeout", "knowledge_unavailable"):
            with self.error(code):
                session("CSV export")
        self.assertEqual(self.client.names, ["conversation_create", "context_search"] * 2)

    def test_direct_failure_after_broad_miss_is_propagated(self):
        session = self.session(broad=True)
        self.client.respond("context_search", {"results": {"knowledge_base": []}})
        self.client.respond("knowledgebase_search", MekoError("transport"))
        with self.error("transport"):
            session("CSV export")
        self.assertEqual(self.client.names, ["conversation_create", "context_search", "knowledgebase_search"])

    def test_skipped_or_failed_next_ticket_cannot_log_to_previous_conversation(self):
        self.client.respond("knowledgebase_search", {"results": []}, {"results": []})
        session = self.session()
        session("CSV export")
        previous = session.cid
        self.assertEqual(session(MARKER).evidence["method"], "skipped")
        self.assertEqual(session.log({}), {"saved": False, "error": "not_searched"})
        session("CSV export")
        self.assertNotEqual(previous, session.cid)
        creations = self.client.args("conversation_create")
        self.assertNotEqual(creations[0]["session_id"], creations[1]["session_id"])
        self.client.respond("conversation_create", MekoError("transport"))
        with self.error("transport"):
            session("CSV export")
        self.assertEqual(session.log({}), {"saved": False, "error": "not_searched"})
        self.assertEqual(self.client.calls.total(), 5)

    def example_result(self, *, broad=False):
        session = self.session(broad=broad)
        if broad:
            self.client.respond("context_search", {"results": {"knowledge_base": []}})
        self.client.respond("knowledgebase_search", {"results": [self.chunk()]})
        result = run(Workspace(scenario("pagination")), "Please fix my CSV export after upgrade", session)
        self.assertEqual(result["status"], "verified_repair")
        return session, result

    def test_sanitized_trace_and_exact_measured_usage_with_five_call_budget(self):
        self.client.max_calls = 5
        session, result = self.example_result(broad=True)
        result["metrics"].update(calls=2, input=80, output=9)
        result.update(question=MARKER, csv=MARKER, usage=[MARKER], facts={"customer": MARKER})
        for event in result["trace"]:
            event["detail"]["untrusted"] = MARKER
        self.client.respond("conversation_add_message", {"message_id": MARKER, "full_response": MARKER})
        self.client.respond("track_token_usage", {"recorded": True, "details": MARKER})
        self.assertEqual(
            session.log(result),
            {"saved": True, "usage_recorded": True, "indexing": "unknown", "extraction": "unknown"},
        )
        self.assertEqual(
            self.client.names,
            [
                "conversation_create",
                "context_search",
                "knowledgebase_search",
                "conversation_add_message",
                "track_token_usage",
            ],
        )
        self.assertNotIn(MARKER, json.dumps(self.client.sent))
        log = self.client.args("conversation_add_message")[0]
        self.assertEqual(
            log["metadata"],
            {
                "outcome": result["status"],
                "procedure": result["used"],
                "sandbox": True,
                "revision": self.cards[0].digest[:12],
                "source": "meko",
                "phase": "auto",
                "retest": "original_export",
                "reason": "exported",
            },
        )
        self.assertEqual(log["plan"], [t["action"] for t in result["trace"]])
        self.assertEqual(log["conversation_id"], session.cid)
        usage = self.client.args("track_token_usage")[0]
        self.assertEqual(usage["conversation_id"], session.cid)
        self.assertEqual((usage["input_tokens"], usage["output_tokens"], usage["total_tokens"]), (80, 9, 89))
        with self.error("budget_exhausted"):
            session("CSV export")
        self.assertEqual(self.client.calls.total(), 5)

    def test_no_model_usage_does_not_report_tokens(self):
        session, result = self.example_result()
        self.client.respond("conversation_add_message", {})
        self.assertEqual(
            session.log(result),
            {"saved": False, "usage_recorded": False, "indexing": "unknown", "extraction": "unknown"},
        )
        self.assertEqual(
            self.client.names, ["conversation_create", "knowledgebase_search", "conversation_add_message"]
        )

    def test_invalid_receipts_are_not_reported_as_saved_or_metered(self):
        session, result = self.example_result()
        result["metrics"].update(calls=1, input=7, output=2)
        for mid, flag in ((True, "false"), ("  ", 1), (None, {"recorded": True})):
            self.client.respond("conversation_add_message", {"message_id": mid})
            self.client.respond("track_token_usage", {"recorded": flag})
            self.assertEqual(
                session.log(result),
                {"saved": False, "usage_recorded": False, "indexing": "unknown", "extraction": "unknown"},
            )

    def test_invalid_categories_and_usage_are_rejected_before_transmission(self):
        session, result = self.example_result()
        for path, bad in (
            (("status",), MARKER),
            (("reason",), MARKER),
            (("used",), MARKER),
            (("trace", 1, "action"), MARKER),
            (("trace", 0, "detail", "intent"), MARKER),
            (("metrics", "calls"), True),
            (("metrics", "input"), -1),
            (("metrics", "output"), MARKER),
            (("trace",), []),
            (("trace",), result["trace"] * 50),
        ):
            with self.subTest(path=path):
                changed = copy.deepcopy(result)
                target = changed
                for k in path[:-1]:
                    target = target[k]
                target[path[-1]] = bad
                with self.error("invalid_trace"):
                    session.log(changed)
        self.assertEqual(self.client.calls.total(), 2)

    def test_timed_out_trace_is_charged_without_automatic_replay(self):
        session, result = self.example_result()
        result["metrics"].update(calls=1, input=7, output=2)
        self.client.respond("conversation_add_message", MekoError("timeout"))
        with self.error("timeout"):
            session.log(result)
        self.assertEqual(self.client.calls["conversation_add_message"], 1)
        self.assertEqual(self.client.calls["track_token_usage"], 0)

    def test_budget_can_stop_a_fallback_without_substituting_an_empty_result(self):
        self.client.max_calls = 2
        self.client.respond("context_search", {"results": {"knowledge_base": []}})
        with self.error("budget_exhausted"):
            self.session(broad=True)("CSV export")
        self.assertEqual(self.client.names, ["conversation_create", "context_search"])

    def test_discovery_retries_only_transient_pre_tool_errors(self):
        with patch.object(
            self.client, "tools", side_effect=[MekoError("timeout"), MekoError("transport"), {}]
        ) as tools:
            self.assertIs(cloud.discover(budget=4, timeout=3, attempts=3), self.client)
            self.connect.assert_called_once_with(budget=4, timeout=3)
            self.assertEqual(tools.call_count, 3)
        for code, calls in (("forbidden", 0), ("timeout", 1)):
            self.client.calls.clear()
            if calls:
                self.client.calls["memory_add"] = calls
            with patch.object(self.client, "tools", side_effect=MekoError(code)) as tools:
                with self.error(code):
                    cloud.discover(attempts=3)
                self.assertEqual(tools.call_count, 1)
        for attempts in (0, 7):
            with self.assertRaises(ValueError):
                cloud.discover(attempts=attempts)

    def test_partial_receipt_does_not_register_even_one_card(self):
        self.stage()
        self.queue_review()
        self.client.respond("memory_promote", {"inserted_ids": self.ids[:-1], "not_found_ids": self.ids[-1:]})
        with self.error("promotion_unverified"):
            cloud.approve(self.client, self.review, confirmed=self.digests)
        self.assertFalse(self.registry.exists())
        with self.error("check_existing_approval"):
            cloud.approve(self.client, self.review, confirmed=self.digests)
        self.assertEqual(self.client.calls["memory_promote"], 1)


if __name__ == "__main__":
    unittest.main()
