"""Exercise the local trust boundary and all product paths without a network provider."""

from __future__ import annotations

import json
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import MagicMock, patch

from relay.demo import memory_lesson, story, story_list
from relay.desk import Desk, review
from relay.engine import Matches
from relay.experience import approved_examples
from relay.ledger import Store
from relay.meko import MekoError
from relay.server import LocalServer


class DeskTests(TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.temp / "fresh.db")
        self.desk = Desk(self.store, cloud=False)
        self.enterContext(patch("relay.desk.model_online", return_value=False))

    def test_demo_is_offline_and_no_hidden_state_appears(self):
        with patch("relay.desk.connect", side_effect=AssertionError):
            pack = self.desk.menu()
            self.assertFalse(pack["source"]["live"])
            self.assertFalse(pack["source"]["snapshot"])
            self.assertEqual(pack["example"]["status"], "verified_repair")
            self.assertEqual(len(pack["stories"]), 10)
            exposed = json.dumps(pack)
            for field in (
                "on_commit",
                "authenticated_member",
                "target_workspace",
                "memory_id",
                "conversation_id",
                "datapack_id",
                "api_key",
                "authority_count",
                "requested_move",
            ):
                self.assertNotIn(field, exposed)
            self.assertFalse(self.store.recent())

    def test_dispositions_in_both_languages(self):
        expected = {
            "P01": "verified_repair",
            "P02": "blocked",
            "P06": "verified_repair",
            "P05": "blocked",
            "P03": "inconclusive",
            "D01": "verified_repair",
            "R01": "verified_resume",
            "R04": "blocked",
            "P10": "escalate",
            "W01": "scope_guidance",
        }
        self.assertEqual(set(expected), {s["id"] for s in story_list()})
        for uid, status in expected.items():
            for lang in ("zh", "en"):
                result = self.desk.process({"id": uid, "lang": lang})
                self.assertEqual(result["status"], status, (uid, lang))
                self.assertEqual(result["metrics"]["writes"], int(status.startswith("verified_")))
                self.assertEqual(bool(result["csv"]), status == "verified_repair")
        self.assertEqual(self.store.summary()["runs"], 20)
        self.assertEqual(self.store.summary()["verified"], 8)

    def test_changes_reset_only_their_instance(self):
        for change, why in {
            "seat_lost": "changed",
            "ack_only": "verification_failed",
            "timeout": "incomplete",
            "no_grant": "not_in_plan",
            "old_fix": "unsupported_fault",
        }.items():
            r = self.desk.process({"id": "P01", "change": change})
            self.assertEqual(r["reason"], why)
            self.assertFalse(r["csv"])
            self.assertEqual(r["metrics"]["writes"], 0)
            again = self.desk.process({"id": "P01"})
            self.assertEqual(again["facts"]["position"], 11)
            self.assertEqual(again["status"], "verified_repair")
        self.assertNotEqual(
            story("P01").state["authenticated_member"], story("P06").state["authenticated_member"]
        )

    def test_untrusted_input_is_never_sent_online(self):
        client = MagicMock()
        live = Desk(self.store, max_live=2, client_factory=client)
        for field in (
            {"text": "example@example.invalid"},
            {"endpoint": "https://example.invalid"},
            {"model": 1},
            {"mode": "baseline"},
            {"omit": ["invented"]},
        ):
            with self.assertRaises(ValueError):
                live.process({"id": "P01", "backend": "meko", **field})
        client.assert_not_called()
        r = self.desk.process({"id": "P01", "text": "Please do not fix my CSV. example@example.invalid"})
        row = self.store.detail(r["run_id"])
        self.assertEqual(row["ticket"], "CUSTOM")
        self.assertNotIn("example@", json.dumps([row, r]))

    def test_live_search_failure_cannot_fall_back_silently(self):
        live = Desk(self.store, max_live=1, client_factory=MagicMock())
        with patch("relay.desk.CloudSession") as cls:
            cls.return_value.registry = {"id": "digest"}
            cls.return_value.side_effect = MekoError("timeout")
            with self.assertRaisesRegex(MekoError, "timeout"):
                live.process({"id": "P01", "backend": "meko"})
            with self.assertRaisesRegex(MekoError, "live_limit"):
                live.process({"id": "P01", "backend": "meko"})
        self.assertEqual(self.store.summary()["runs"], 0)

    def test_no_private_fields_in_a_live_response(self):
        live = Desk(self.store, max_live=1, client_factory=MagicMock())
        sentinel = "must-not-leak"
        with patch("relay.desk.CloudSession") as cls:
            cls.return_value.registry = {"id": "digest"}
            cls.return_value.return_value = Matches(
                approved_examples(),
                {
                    "backend": "meko",
                    "method": "knowledgebase_search",
                    "terms": sentinel,
                    "trace": sentinel,
                    "band": sentinel,
                    "memory_id": sentinel,
                    "datapack_id": sentinel,
                },
            )
            cls.return_value.log.return_value = {"saved": True}
            result = live.process({"id": "P01", "backend": "meko"})
        self.assertEqual(result["used"], "pages")
        self.assertEqual(result["remaining"], 0)
        self.assertNotIn(sentinel, json.dumps(result))

    def test_the_lab_cannot_enable_an_edited_card(self):
        for k, n in [("pages", 4), ("events", 3), ("digest", 2)]:
            lesson = memory_lesson(k)
            edited = review({"id": k, "remove": lesson["omitted"]})
            self.assertFalse(edited["passed"] or edited["approved"])
            self.assertEqual(sum(not x["passed"] for x in edited["cases"]), n)
            original = review({"id": k, "remove": []})
            self.assertTrue(original["original"] and original["passed"])
            self.assertEqual(original["digest"], lesson["digest"])
        self.assertEqual(self.desk.process({"id": "P02"})["metrics"]["writes"], 0)

    def test_omission_is_per_request(self):
        r = self.desk.process({"id": "P01", "omit": ["pages"]})
        self.assertEqual(r["status"], "escalate")
        self.assertNotIn("pages", r["trace"][1]["detail"]["matches"])
        self.assertEqual(self.desk.process({"id": "P01"})["used"], "pages")

    def test_http_origin_and_asset_boundary(self):
        root = self.temp / "app"
        root.mkdir()
        (root / "index.html").write_text("test-only")
        (self.temp / "private.js").write_text("never-return-this")
        with LocalServer(0, self.desk, root) as server:
            th = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            th.start()

            def fetch(path, expected, method="GET", body=None, **headers):
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    conn.request(method, path, headers=headers, body=body)
                    response = conn.getresponse()
                    raw = response.read()
                    self.assertEqual(response.status, expected, (method, path, raw[:120]))
                    self.assertNotIn(b"never-return-this", raw)
                    self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
                    self.assertIn("frame-ancestors 'none'", response.getheader("Content-Security-Policy"))
                    return raw
                finally:
                    conn.close()

            try:
                self.assertEqual(fetch("/", 200), b"test-only")
                for path in (
                    "/.env",
                    "/.local/",
                    "/assets/../../private.js",
                    "/assets/%2e%2e/private.js",
                    "/api/approve",
                    "/web",
                    "/history",
                    "/assets/main.js.map",
                    "/api/history/invalid",
                ):
                    fetch(path, 404)
                fetch("/api/history", 403, Origin="https://example.invalid")
                fetch("/api/desk", 403, Host="example.invalid")
                body = json.dumps({"id": "P01"})
                fetch("/api/run", 403, "POST", body)
                headers = {"Content-Type": "application/json", "X-Relay-Desk": "1"}
                fetch("/api/run", 403, "POST", body, Origin="null", **headers)
                fetch("/api/run", 400, "POST", "{}", **headers)
                fetch("/api/run", 400, "POST", "[", **headers)
                fetch("/api/run", 413, "POST", "a" * 8193, **headers)
                r = json.loads(fetch("/api/run", 200, "POST", body, **headers))
                signed = json.loads(fetch("/api/history/" + r["run_id"], 200))
                self.assertTrue(signed["verified"])
                self.assertNotIn("csv", signed)
            finally:
                server.shutdown()
                th.join(timeout=3)
