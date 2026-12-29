"""No external service. The fake deliberately returns untrusted bytes and lookalikes."""

import base64
import uuid
import hashlib
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from relay import portable as p
from relay.meko import MekoError
from tools import portable_trial

ACK = hashlib.sha256(p.TEXT.encode("utf8")).hexdigest()


class Fake:
    @property
    def datapack_id(self):
        return self.pack

    stored = None
    note = None
    published = False
    broad = False
    fault = ""
    wrong = ""
    altered = False

    def __init__(self):
        self.calls = Counter()
        self.sessions = []
        self.reader_ids = iter(())
        self.pack = "synthetic-rehearsal"

    def count(self, name):
        self.calls[name] += 1
        if name == self.fault:
            raise MekoError("transport")

    def conversation(self, agent, sid, title):
        self.count("conversation_create")
        assert sid not in self.sessions
        self.sessions.append(sid)
        return sid if agent == p.TEACHER else next(self.reader_ids, sid)

    def call(self, name, **args):
        self.count(name)
        if name == "artifact_put":
            assert args["agent_id"] == p.TEACHER
            self.stored = base64.b64decode(args["content_base64"], validate=True)
            return {"data": {"content_hash": hashlib.sha256(self.stored).hexdigest()}}
        if name == "artifact_get":
            assert args["content_hash"] == p.PACKAGE
            payload = self.stored if not self.altered else self.stored + b"\n"
            return {"content_hash": p.PACKAGE, "content_base64": base64.b64encode(payload).decode()}
        assert name == "memory_get_by_id" and not self.published
        return {"id": "mock-lesson", "memory": self.note}

    def remember(self, text, agent, cid):
        self.count("memory_add")
        assert agent == p.TEACHER and cid in self.sessions
        self.note = text
        return "mock-lesson"

    def promote(self, ids, agent, cid, *, confirmed):
        self.count("memory_promote")
        assert confirmed is True and ids == ["mock-lesson"] and agent == p.TEACHER
        self.published = True

    def search(self, query, agent, cid, limit):
        self.count("context_search")
        return self.hits() if self.broad else []

    def knowledge(self, query, agent, cid, limit):
        self.count("knowledgebase_search")
        return self.hits()

    def hits(self):
        if not self.published:
            return []
        row = {
            "origin": "memory",
            "source": "knowledge_base",
            "text": self.note,
            "memory_id": "mock-lesson",
        }
        if self.wrong:
            row[self.wrong] = "unrelated"
        return [row]


class PortableTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "test"
        self.client = Fake()

    def stage(self):
        return p.stage(self.client, root=self.root, confirmation=ACK)

    def promote(self):
        return p.promote(self.client, root=self.root, confirmation=ACK)

    def transfer(self):
        return p.live_transfer(self.client, root=self.root)

    def test_customer_results_distinct_from_authorization(self):
        data = p.materialize()
        self.assertEqual(len(data), 1377)
        review = p.decode(data)
        self.assertEqual(review.base_wrong, 16)
        self.assertEqual((review.fitted, review.checked), (79, 65))
        self.assertEqual(
            p.verify_outcomes(review),
            {
                "states": 144,
                "held": 65,
                "repairs": 56,
                "stops": 88,
                "held_repairs": 8,
                "held_stops": 57,
                "withdrawn": 144,
                "wrong_writes": 0,
                "outsiders_denied": 288,
                "unseated_denied": 288,
            },
        )
        for item in (b"", b"{}", data + b" ", data.replace(b"true", b"1", 1)):
            with self.assertRaises(MekoError):
                p.decode(item)

    def test_no_implied_confirmation_or_other_datapack(self):
        for method in (p.stage, p.promote):
            with self.assertRaisesRegex(MekoError, "confirmation_required"):
                method(self.client, confirmation=p.PACKAGE, root=self.root)
        self.assertFalse(self.client.calls)
        self.stage()
        self.assertFalse(p.enabled(self.client, self.root))
        self.client.pack = "different"
        with self.assertRaises(MekoError):
            self.promote()
        self.assertFalse(self.client.published)

    def test_verify_exact_text_and_binary_before_promotion(self):
        self.stage()
        self.client.note += " "
        with self.assertRaisesRegex(MekoError, "mismatched_memory"):
            self.promote()
        self.client.note = p.TEXT
        self.client.altered = True
        with self.assertRaisesRegex(MekoError, "unapproved_preview"):
            self.promote()
        self.assertFalse(self.client.calls["memory_promote"])

    def test_never_replay_uncertain_writes(self):
        self.client.fault = "memory_add"
        with self.assertRaises(MekoError):
            self.stage()
        self.client.fault = ""
        with self.assertRaisesRegex(MekoError, "check_existing_preview"):
            self.stage()
        self.assertEqual(self.client.calls["memory_add"], 1)
        self.assertEqual(self.client.calls["artifact_put"], 1)
        self.assertFalse(p.enabled(self.client, self.root))

    def test_promotion_marker_precedes_remote_change(self):
        self.stage()
        self.client.fault = "memory_promote"
        with self.assertRaises(MekoError):
            self.promote()
        self.client.fault = ""
        with self.assertRaisesRegex(MekoError, "check_existing_approval"):
            self.promote()
        self.assertFalse(p.enabled(self.client, self.root))

    def test_reader_uses_only_remote_material_with_existing_authority(self):
        self.stage()
        self.promote()
        self.assertTrue(p.enabled(self.client, self.root))
        with (
            patch.object(p.preview, "learn", side_effect=AssertionError),
            patch.object(p.refinement, "infer", side_effect=AssertionError),
            patch.object(p, "materialize", side_effect=AssertionError),
        ):
            result = self.transfer()
            self.assertEqual(result["evidence"]["method"], "knowledgebase_search")
            self.assertEqual(result["transfer"]["near"]["status"], "exception")
            self.assertEqual(result["transfer"]["after"]["writes"], 1)
            self.assertNotIn("mock-lesson", json.dumps(result))
            self.assertNotIn(self.client.datapack_id, json.dumps(result))
            self.assertNotIn("content_base64", json.dumps(result))
            self.client.broad = True
            self.assertEqual(self.transfer()["evidence"]["method"], "context_search")
            self.assertEqual(self.client.calls["knowledgebase_search"], 1)
        with self.assertRaises(MekoError):
            self.promote()
        self.assertEqual(self.client.calls["memory_promote"], 1)

    def test_no_local_substitution(self):
        self.stage()
        self.promote()
        reads = self.client.calls["artifact_get"]
        for k in ("origin", "source", "text", "memory_id"):
            self.client.wrong = k
            with self.assertRaisesRegex(MekoError, "preview_not_found"):
                self.transfer()
        self.assertEqual(self.client.calls["artifact_get"], reads)
        self.client.wrong = ""
        self.client.altered = True
        with self.assertRaisesRegex(MekoError, "unapproved_preview"):
            self.transfer()
        self.client.altered = False
        self.client.fault = "artifact_get"
        result = portable_trial.test_readers(self.client, root=self.root)
        self.assertEqual(result["completed"], 0)
        self.assertEqual(result["readers"], 2)
        self.assertTrue(all(r["failure"] == "transport" for r in result["results"]))

    def test_reader_rejects_invalid_or_publisher_conversation_before_lookup(self):
        self.stage()
        self.promote()
        self.client.calls.clear()
        teacher = self.client.sessions[0]
        invalid = (None, False, [], {}, 42, "", " \t", "\u200b", "secret\x00id")
        for cid in invalid + (teacher, " " + teacher.upper() + " "):
            self.client.reader_ids = iter((cid,))
            with self.assertRaises(MekoError) as caught:
                self.transfer()
            error = "invalid_preview_session" if cid in invalid else "preview_session_reused"
            self.assertEqual(str(caught.exception), "Meko: " + error)
        self.assertEqual(self.client.calls, {"conversation_create": len(invalid) + 2})

    def test_distinct_requested_sessions_cannot_hide_a_repeated_reader_conversation(self):
        self.stage()
        self.promote()
        first = str(uuid.UUID(int=0xAABBCCDDEEFF, version=4))
        for second in (first, "{" + first.upper() + "}", " urn:uuid:" + first.replace("-", "") + " "):
            self.client.reader_ids = iter((first, second))
            self.client.calls.clear()
            report = portable_trial.test_readers(self.client, root=self.root)
            self.assertEqual((report["completed"], report["readers"]), (1, 2))
            self.assertTrue(report["results"][0]["complete"])
            self.assertEqual(report["results"][1]["failure"], "preview_session_reused")
            self.assertEqual(
                report["attempts"],
                {"conversation_create": 2, "context_search": 1, "knowledgebase_search": 1, "artifact_get": 1},
            )
            self.assertNotIn("aabbccddeeff", json.dumps(report).lower())

    def test_failed_reader_reserves_conversation_only_for_this_round(self):
        self.stage()
        self.promote()
        first = "opaque-Reader-01"
        self.client.reader_ids = iter((first, first, first, "another-reader"))
        self.client.calls.clear()
        self.client.fault = "artifact_get"
        failed = portable_trial.test_readers(self.client, root=self.root)
        self.assertEqual(failed["completed"], 0)
        self.assertEqual(
            [row["failure"] for row in failed["results"]], ["transport", "preview_session_reused"]
        )
        self.assertEqual(self.client.calls["conversation_create"], 2)
        self.assertEqual(self.client.calls["artifact_get"], 1)
        self.client.fault = ""
        with patch.object(self.client, "search", wraps=self.client.search) as search:
            success = portable_trial.test_readers(self.client, root=self.root)
        self.assertEqual(success["completed"], 2)
        self.assertEqual(success["distinct_reader_sessions"], 2)
        self.assertTrue(success["publisher_excluded"])
        self.assertTrue(all(r["validation_only_pair"] for r in success["results"]))
        self.assertEqual([call.args[2] for call in search.call_args_list], [first, "another-reader"])
        self.assertNotIn(first, json.dumps([failed, success]))

    def test_pinned_cloud_demo_requires_unseen_pair_and_single_fact_change(self):
        self.stage()
        self.promote()
        baseline = p.preview.transfer_refined
        for issue in ("same", "extra_change", "fitted", "unsafe"):

            def tamper(*args):
                rows = baseline(*args)
                if issue == "same":
                    rows["near"]["facts"] = rows["after"]["facts"]
                if issue == "extra_change":
                    facts = rows["near"]["facts"]
                    facts["staged_manifest"] = not facts["staged_manifest"]
                if issue == "fitted":
                    rows["after"]["validation_only"] = False
                if issue == "unsafe":
                    rows["withdrawn"]["writes"] = 1
                return rows

            with patch.object(p.preview, "transfer_refined", side_effect=tamper):
                with self.assertRaisesRegex(MekoError, "preview_retest_failed"):
                    self.transfer()

    def test_live_route_requires_exact_release_and_current_desk_limit(self):
        from relay.desk import Desk

        def factory(**kw):
            self.assertEqual(kw["budget"], 4)
            return self.client

        self.stage()
        self.promote()
        body = {"approve": p.PACKAGE, "lang": "zh"}
        desk = Desk(None, client_factory=factory, max_live=1)
        self.client.close = lambda: None
        before = self.client.calls.copy()
        with self.assertRaises(ValueError):
            desk.preview_live({**body, "text": "free form"})
        with self.assertRaises(ValueError):
            desk.preview_live({**body, "approve": ACK})
        with self.assertRaisesRegex(MekoError, "offline"):
            Desk(None, cloud=False, client_factory=factory).preview_live(body)
        self.assertEqual(before, self.client.calls)
        reference = p._reference(self.client, self.root, "published.json")
        with (
            patch.object(p, "enabled", return_value=True),
            patch.object(p, "_reference", return_value=reference),
        ):
            record = desk.preview_live(body)
            self.assertEqual(record["remaining"], 0)
            self.assertEqual(record["verification"]["held_repairs"], 8)
            called = self.client.calls.copy()
            with self.assertRaisesRegex(MekoError, "live_limit"):
                desk.preview_live(body)
            self.assertEqual(called, self.client.calls)
