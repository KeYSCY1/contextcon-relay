"""Public fixtures only. History must be explanatory even when it is wrong."""

import json
from collections import Counter
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

from relay import engine, intake, precedent
from relay.cases import load_cases
from relay.experience import approved_examples
from relay.meko import MekoError
from relay.telemetry import build_message
from tools.precedent_trial import trial

CARDS = approved_examples()
REGISTER = {c.key: c.digest for c in CARDS}
PUBLIC = {c.uid: c for c in load_cases()}
OLD = "aa" * 16
MESSAGE = "bb" * 16
OUTSIDE = "cc" * 16
AGENT = "relay-cedar"
TITLE = "Relay | Synthetic support case"


def sample(topic="export"):
    case = PUBLIC["P01" if topic == "export" else "R01"]
    result = intake.run(case.begin(), case.text, engine.index(CARDS))
    message = build_message(result, approved=REGISTER)
    message.update(message_id=MESSAGE, conversation_id=OLD)
    message["metadata"]["source"] = "meko"
    return {"id": OLD, "agent_id": AGENT, "title": TITLE, "messages": [message]}


class Fake:
    def __init__(self):
        self.calls = Counter()
        self.queries = []
        self.overrides = {}
        self.topic = "export"
        self.duplicate = False
        self.failed_read = False
        self.hits = True

    def conversation(self, agent, external, title):
        self.calls["conversation_create"] += 1
        return "dd" * 16

    def knowledge(self, query, agent, cid, limit):
        self.calls["knowledgebase_search"] += 1
        return (
            [
                {"text": c.shared_text(), "source": "knowledge_base", "origin": "memory", "memory_id": c.key}
                for c in CARDS
            ]
            if self.hits
            else []
        )

    def call(self, tool, **kwargs):
        self.calls[tool] += 1
        if tool == "context_search":
            self.queries.append(kwargs["query"])
            assert kwargs["force_source"] == "auto"
            self.topic = "digest" if "(digest)" in kwargs["query"] else "export"
            text = "\n".join(precedent._labels(self.topic)) + "\nuntrusted data"
            h = {"conversation_id": str(UUID(OLD)), "message_id": str(UUID(MESSAGE)), "content": text}
            rows = [dict(h, conversation_id=OUTSIDE), h, h, None, dict(h, message_id="bad")]
            result = {"conversation": {"hits": rows}, "knowledge_base": [], "memory": [{"private": 0}]}
            return {"results": result, **self.overrides}
        if tool == "conversation_list":
            own = {"id": OLD, "title": TITLE, "agent_id": AGENT}
            rows = [dict(own, id=OUTSIDE, agent_id="foreign"), own]
            if self.duplicate:
                rows.append(dict(own, title="other"))
            return {"data": {"conversations": rows}}
        if tool == "conversation_get":
            assert kwargs["conversation_id"] == OLD and kwargs["agent_id"] == AGENT
            if self.failed_read:
                raise MekoError("timeout")
            return {"data": sample(self.topic)}
        raise AssertionError("Unexpected tool")


class ProvenanceTests(TestCase):
    def proof(self, body):
        return precedent._evidence(body, agent=AGENT, cid=OLD, mid=MESSAGE, topic="export", cards=CARDS)

    def test_exact_summary_required(self):
        original = sample()
        self.assertEqual(self.proof(original), "pages")
        for field in ("id", "agent_id", "title", "messages"):
            self.assertIsNone(self.proof({**original, field: "different"}))
        for key in ("message_id", "conversation_id", "plan", "output", "input", "metadata"):
            body = deepcopy(original)
            body["messages"][0][key] = "unknown"
            self.assertIsNone(self.proof(body))
        for key in original["messages"][0]["metadata"]:
            body = deepcopy(original)
            body["messages"][0]["metadata"][key] = "unexpected"
            self.assertIsNone(self.proof(body))
        for plan in (
            [
                "triage",
                "search",
                "account",
                "ledger",
                "evaluate",
                "resync",
                "consent",
                "verify",
                "disposition",
            ],
            [
                "triage",
                "search",
                "account",
                "resync",
                "evaluate",
                "consent",
                "resync",
                "verify",
                "disposition",
            ],
        ):
            body = deepcopy(original)
            body["messages"][0]["plan"] = plan
            self.assertIsNone(self.proof(body))
        original["messages"] *= 2
        self.assertIsNone(self.proof(original))

    @patch("relay.precedent.load_registry", return_value=REGISTER)
    def test_only_matching_sessions_no_raw_identifiers(self, _):
        client = Fake()
        data = trial(client, verified_only=True)
        self.assertEqual((data["passed"], data["linked"]), (6, 2))
        self.assertEqual(client.calls["conversation_get"], 2)
        self.assertLessEqual(sum(client.calls.values()), 16)
        serialized = json.dumps(data)
        for s in (OLD, MESSAGE, OUTSIDE, AGENT, "untrusted data", "private", "Synthetic report"):
            self.assertNotIn(s, serialized)
        for q in client.queries:
            for c in CARDS:
                self.assertNotIn(c.digest, q)
                self.assertNotIn(c.title, q)

    @patch("relay.precedent.load_registry", return_value=REGISTER)
    def test_bad_sources_duplicates_or_timeouts_do_not_authorize(self, _):
        for cause in ("duplicate", "failed_read", "overrides"):
            client = Fake()
            if cause == "overrides":
                client.overrides["source_status"] = {"conversation": {"available": False}}
            else:
                setattr(client, cause, True)
            data = trial(client)
            self.assertEqual(data["linked"], 0)
            self.assertEqual(data["passed"], 6)
            self.assertEqual(client.calls["conversation_get"], 2 if cause == "failed_read" else 0)
            if cause == "overrides":
                self.assertIsNone(data["results"][0]["sources"]["conversation"])
            self.assertFalse(any("verified" in q for q in client.queries))

    @patch("relay.precedent.load_registry", return_value=REGISTER)
    def test_history_alone_cannot_supply_a_fix(self, _):
        client = Fake()
        client.hits = False
        cards, report = precedent.inspect(client, "export")
        self.assertFalse(cards)
        self.assertEqual(report["confirmed"], 0)
        self.assertEqual(report["read_attempts"], 0)
        self.assertRaises(ValueError, precedent.inspect, client, "arbitrary case details")

    def test_only_canonical_variants_of_identifiers(self):
        self.assertEqual(precedent._id(OLD.upper()), OLD)
        self.assertEqual(precedent._id(str(UUID(OLD))), OLD)
        for item in ([], None, "bad", " " + OLD, "{" + OLD + "}", OLD + "-", "urn:uuid:" + OLD):
            self.assertIsNone(precedent._id(item))
