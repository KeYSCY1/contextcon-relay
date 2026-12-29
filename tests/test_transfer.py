"""Independent sessions, version pinning, no cloud fallback and safe receipts."""

import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from relay.desk import Desk
from relay.experience import approved_examples
from relay.ledger import Store
from relay.meko import MekoError
from relay.release import checksum, encoded, local_report
from relay.workshop import handoff
from tests.test_cloud import OfflineMeko
from tests.test_workshop import STEPS


def exercise(key, lang="zh"):
    body = {"id": key, "lang": lang, "steps": STEPS[key]}
    return {**body, "approve": handoff(body)["card"]["digest"]}


class HandoffCloudTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = approved_examples()
        cls.report = encoded(local_report())
        cls.registry = {"private-" + card.key: card.digest for card in cls.cards}

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("relay.transfer.load_registry", return_value=self.registry))
        self.store = Store(self.directory / "workshop.sqlite")
        self.factory = Mock()
        self.desk = Desk(self.store, max_live=40, client_factory=self.factory)

    def provider(self, *, hits=True, damaged=False, missing_artifact=False, unconfirmed=False):
        c = OfflineMeko(16)
        c.tools()
        for k in ("artifact_get", "conversation_get"):
            c._catalog[k] = {"name": k}
        c.respond(
            "artifact_get",
            {
                "content_hash": checksum(self.report),
                "content_base64": base64.b64encode(b"bad" if missing_artifact else self.report).decode(),
            },
        )
        returned = (
            [
                {
                    "metadata_filters": {"source": "memory", "memory_id": "private-" + card.key},
                    "chunk_text": card.shared_text() + ("corrupt" if damaged else ""),
                }
                for card in self.cards
            ]
            if hits
            else []
        )

        def readback():
            current = c.args("conversation_get")[-1]["conversation_id"]
            sent = next(x for x in c.args("conversation_add_message") if x["conversation_id"] == current)
            return {"messages": [{} if unconfirmed else sent], "private": "never_return"}

        for _ in range(2):
            c.respond("context_search", {"results": {"knowledge_base": []}})
            c.respond("knowledgebase_search", {"results": returned})
            c.respond("conversation_add_message", {"message_id": "private-message", "other": "never_return"})
            c.respond("conversation_get", readback)
        if unconfirmed:
            c.respond("conversation_get", readback, readback)
        self.factory.return_value = c
        return c

    def test_all_three_handoffs_are_separate_and_filtered(self):
        for p in STEPS:
            for lang in ("en", "zh"):
                with self.subTest(key=p, lang=lang):
                    c = self.provider()
                    data = self.desk.teach_live(exercise(p, lang))
                    t = data["transfer"]
                    self.assertTrue(
                        t["proof"]["selected"] and t["proof"]["protected"] and t["proof"]["recovered"]
                    )
                    self.assertTrue(t["proof"]["control_fetched"])
                    self.assertTrue(t["enabled"]["logging"]["readback"])
                    self.assertEqual(t["enabled"]["used"], p)
                    self.assertEqual(t["omitted"]["status"], "escalate")
                    self.assertNotIn(p, t["omitted"]["matches"])
                    self.assertEqual(len(t["omitted"]["matches"]), 2)
                    self.assertEqual(t["lookalike"]["writes"], 0)
                    self.assertEqual(c.calls["conversation_create"], 3)
                    self.assertEqual(c.calls["knowledgebase_search"], 2)
                    self.assertEqual(c.calls["conversation_get"], 2)
                    self.assertEqual(
                        c.calls["memory_add"] + c.calls["memory_promote"] + c.calls["artifact_put"], 0
                    )
                    lookups = c.args("knowledgebase_search")
                    self.assertNotEqual(lookups[0]["agent_id"], lookups[1]["agent_id"])
                    self.assertNotEqual(lookups[0]["conversation_id"], lookups[1]["conversation_id"])
                    public = json.dumps(data)
                    for private in (
                        "case-000",
                        "private-",
                        "never_return",
                        "memory_id",
                        "conversation_id",
                        "datapack_id",
                    ):
                        self.assertNotIn(private, public)
        self.assertEqual(self.store.summary()["runs"], 0)

    def test_empty_or_changed_hit_cannot_be_backfilled(self):
        for options in ({"hits": False}, {"damaged": True}):
            self.provider(**options)
            result = self.desk.teach_live(exercise("pages"))["transfer"]
            self.assertFalse(result["proof"]["fetched"])
            self.assertFalse(result["proof"]["recovered"])
            self.assertEqual(result["enabled"]["writes"], 0)
            self.assertEqual(result["enabled"]["matches"], [])

    def test_absent_or_mismatched_artifact_stops_before_search(self):
        c = self.provider(missing_artifact=True)
        with self.assertRaisesRegex(MekoError, "artifact_mismatch"):
            self.desk.teach_live(exercise("digest"))
        self.assertFalse(c.calls["knowledgebase_search"])

    def test_receipt_does_not_equal_readback(self):
        self.provider(unconfirmed=True)
        with patch("relay.transfer.sleep"):
            log = self.desk.teach_live(exercise("events"))["transfer"]["enabled"]["logging"]
        self.assertTrue(log["saved"])
        self.assertFalse(log["readback"])

    def test_no_network_until_valid_demo_approval_and_budget(self):
        body = exercise("pages")
        for change in (
            {"approve": None},
            {"approve": "unknown"},
            {"steps": []},
            {"model": 1},
            {"text": "free text"},
            {"publish": True},
        ):
            with self.assertRaises(ValueError):
                self.desk.teach_live({**body, **change})
        for options in ({"cloud": False, "max_live": 20}, {"max_live": 1}):
            with self.assertRaisesRegex(MekoError, "live_limit"):
                Desk(self.store, client_factory=self.factory, **options).teach_live(body)
        self.factory.assert_not_called()

    def test_deferred_audit_reads_only_and_keeps_initial_count(self):
        from tools.verify_handoff import evaluate

        c = self.provider(unconfirmed=True)
        prior = c.call

        def deliver(name, **args):
            if name == "conversation_get" and c.calls[name] >= 4:
                c.calls[name] += 1
                sent = next(
                    record
                    for record in c.args("conversation_add_message")
                    if record["conversation_id"] == args["conversation_id"]
                )
                return {"messages": [sent]}
            return prior(name, **args)

        with (
            patch.object(c, "call", side_effect=deliver),
            patch("relay.transfer.sleep"),
            patch("tools.verify_handoff.sleep"),
        ):
            stats = evaluate(c, groups=1)["summary"]
        self.assertEqual(
            (stats["exact_readbacks"], stats["delayed_attempts"], stats["final_matches"]), (0, 2, 2)
        )
        self.assertEqual(c.calls["conversation_add_message"], 2)
        self.assertEqual(c.calls["conversation_get"], 6)
        self.assertNotIn("private", json.dumps(stats))

    def test_timeout_after_add_keeps_lost_ack_and_no_repeated_write(self):
        c = self.provider()
        prior = c.call

        def lose_ack(name, **args):
            result = prior(name, **args)
            if name == "conversation_add_message":
                raise MekoError("timeout")
            return result

        with patch.object(c, "call", side_effect=lose_ack):
            transfer = self.desk.teach_live(exercise("pages"))["transfer"]
        self.assertEqual(c.calls["conversation_add_message"], 2)
        for k in ("enabled", "lookalike"):
            log = transfer[k]["logging"]
            self.assertFalse(log["saved"])
            self.assertTrue(log["readback"])
            self.assertEqual(log["error"], "timeout")
