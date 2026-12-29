"""Synthetic fixtures only. Every HTTPS request is intercepted in process."""

import http.client
import io
import json
import traceback
import unittest
from collections import deque
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from relay.meko import MekoClient, MekoError
from tools.check_meko import CORE
from tools.check_meko import main as check_meko

KEY = "offline-placeholder"
PACK = "synthetic-pack"
CID = "synthetic-conversation"
MID = "123e4567-e89b-12d3-a456-426614174000"


def catalog(*names, cursor=None):
    return {"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in names], "nextCursor": cursor}


def tool_body(d):
    return {"content": [{"type": "text", "text": json.dumps(d)}], "isError": False}


class Response(io.BytesIO):
    def __init__(self, payload=b"", *, status=200, kind="application/json", session=None):
        super().__init__(payload)
        self.status = status
        self.headers = {"content-type": kind, "mcp-session-id": session}

    def getheader(self, key, default=None):
        return self.headers.get(key.lower(), default)


class Connection:
    """Capture requests and serve raw bytes or automatically enveloped results."""

    def __init__(self, sent, queue):
        self.sent = sent
        self.queue = queue

    def connect(self):
        pass

    def request(self, method, target, data, headers):
        self.sent.append((method, target, json.loads(data), headers))

    def getresponse(self):
        r = self.queue.popleft()
        if isinstance(r, Exception):
            raise r
        if isinstance(r, dict):
            body = {"jsonrpc": "2.0", "id": self.sent[-1][2]["id"], "result": r}
            return Response(json.dumps(body).encode())
        return r

    def close(self):
        pass


class MekoTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.queue = deque()
        self.network = self.enterContext(patch("relay.meko.http.client.HTTPSConnection"))
        self.network.side_effect = lambda *a, **kw: Connection(self.requests, self.queue)
        self.client = MekoClient(KEY, PACK)

    def assert_code(self, code, fn, *args, **kwargs):
        with self.assertRaises(MekoError) as raised:
            fn(*args, **kwargs)
        self.assertEqual(raised.exception.code, code)
        self.assertNotIn(KEY, "".join(traceback.format_exception(raised.exception)))

    def test_config_and_budget_prevent_network(self):
        with patch("relay.meko.os.environ", {}):
            self.assert_code("missing_config", MekoClient.from_env)
        self.assert_code("invalid_config", MekoClient, KEY + "\r\n", PACK)
        self.assert_code("datapack_mismatch", self.client.call, "context_search", datapack_id="other")
        self.assert_code("tool_not_allowed", self.client.call, "datapack_delete")
        self.assert_code("budget_exhausted", MekoClient(KEY, PACK, max_calls=0).call, "context_search")
        self.assert_code("invalid_search", self.client.search, "problem", "a", CID, limit=0)
        self.network.assert_not_called()
        self.assertNotIn(KEY, repr(self.client))

    def test_modern_handshake_pagination_caching_and_headers(self):
        self.queue.extend(
            [catalog("context_search", cursor="next"), catalog("conversation_create"), tool_body({"id": CID})]
        )
        tools = self.client.tools()
        self.assertEqual(set(tools), {"context_search", "conversation_create"})
        self.assertEqual(self.client.tools(), tools)
        self.assertEqual(self.client.conversation("A", "ticket:A", "升级后无法导出"), CID)
        self.assertEqual(len(self.requests), 3)
        for n, (method, target, body, headers) in enumerate(self.requests, 1):
            self.assertEqual((method, target, body["id"]), ("POST", "/mcp", n))
            self.assertEqual(headers["Authorization"], f"Bearer {KEY}")
            self.assertTrue(headers["User-Agent"])
            self.assertIn("text/event-stream", headers["Accept"])
            self.assertEqual(headers["Mcp-Method"], body["method"])
            self.assertEqual(headers["MCP-Protocol-Version"], "2026-07-28")
            self.assertEqual(
                body["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"],
                headers["MCP-Protocol-Version"],
            )
            self.assertNotIn(KEY, json.dumps(body))
        self.assertEqual(self.requests[1][2]["params"]["cursor"], "next")
        self.assertEqual(headers["Mcp-Name"], "conversation_create")
        self.assertEqual(
            body["params"]["arguments"],
            {"agent_id": "A", "session_id": "ticket:A", "title": "升级后无法导出", "datapack_id": PACK},
        )
        for call in self.network.call_args_list:
            self.assertEqual(call.args, ("mcp.mekodata.ai",))

    def test_legacy_handshake_and_session(self):
        legacy = {"id": 2, "jsonrpc": "2.0", "result": {"protocolVersion": "2025-06-18"}}
        self.queue.extend(
            [
                Response(b"missing session", status=400),
                Response(json.dumps(legacy).encode(), session="test-session"),
                Response(status=202),
                catalog("conversation_create"),
                tool_body({"conversation_id": CID}),
            ]
        )
        self.assertEqual(self.client.conversation("A", "A:test", "Test"), CID)
        self.assertEqual(self.client.protocol_version, "2025-06-18")
        self.assertEqual(
            [r[2]["method"] for r in self.requests],
            ["tools/list", "initialize", "notifications/initialized", "tools/list", "tools/call"],
        )
        self.assertNotIn("id", self.requests[2][2])
        for _, _, body, headers in self.requests[2:]:
            self.assertEqual(headers["Mcp-Session-Id"], "test-session")
            self.assertEqual(headers["MCP-Protocol-Version"], "2025-06-18")
            self.assertNotIn("_meta", body["params"])
        self.queue.append(Response(status=404))
        self.assert_code("session_expired", self.client.conversation, "A", "A:test", "Test")
        self.assertIsNone(self.client.protocol_version)
        self.assertEqual(len(self.requests), 6)  # failed operation was not retried

    def test_modern_error_does_not_trigger_legacy_fallback(self):
        self.queue.append(Response(b'{"error":{"code":-32020}}', status=400))
        self.assert_code("http_400", self.client.tools)
        self.assertEqual(len(self.requests), 1)

    def test_unknown_tool_and_cursor_loop(self):
        self.queue.extend([catalog("a", cursor="x"), catalog("b", cursor="x"), catalog("unknown")])
        self.assert_code("invalid_tool_cursor", self.client.tools)
        self.assert_code("tool_unavailable", self.client.call, "context_search")
        self.assertEqual(self.client.calls.total(), 0)

    def test_json_fields_follow_discovered_schema_without_write_retry(self):
        tools = catalog("conversation_add_message")
        tools["tools"][0]["inputSchema"]["properties"] = {
            "metadata": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            "plan": {"type": "array"},
        }
        self.queue.extend(
            [
                tools,
                tool_body(
                    {"status": "accepted", "message_id": "t1", "memory_extraction_skipped": "quota_exceeded"}
                ),
            ]
        )
        result = self.client.call(
            "conversation_add_message",
            agent_id="A",
            conversation_id=CID,
            input="question",
            output="result",
            metadata={"tag": "验收"},
            seed="test",
            plan=["verify"],
        )
        args = self.requests[-1][2]["params"]["arguments"]
        self.assertEqual(json.loads(args["metadata"]), {"tag": "验收"})
        self.assertEqual(args["plan"], ["verify"])
        self.assertEqual(result["memory_extraction_skipped"], "quota_exceeded")
        self.assertEqual(self.client.calls["conversation_add_message"], 1)

    def test_sse_with_comments_progress_multiline_and_keepalive(self):
        data = (
            b": ping\r\n\r\nevent: message\r\n"
            b'data: {"jsonrpc":"2.0", "method":"notifications/progress"}\r\n\r\n'
            b'data: {"jsonrpc":"2.0","id":1,\n'
            b'data: "result":{"tools":[{"name":"context_search"}]}}\n\n'
            b": remains open\n"
        )
        self.queue.append(Response(data, kind="text/event-stream; charset=utf-8"))
        self.assertIn("context_search", self.client.tools())

    def test_sse_truncation_and_size_bound(self):
        self.queue.append(Response(b'data: {"id":1}\n', kind="text/event-stream"))
        self.assert_code("incomplete_stream", self.client.tools)
        with patch("relay.meko._MAX_BYTES", 6):
            for kind in ("application/json", "text/event-stream"):
                self.queue.append(Response(b"0123456789", kind=kind))
                self.assert_code("response_too_large", self.client.tools)

    def test_standard_library_http_chunked_sse(self):
        # Run through the stdlib's actual HTTP framing, without opening a socket.
        first = b'event: message\r\ndata: {"jsonrpc":"2.0","id":1,"result":'
        last = b'{"tools":[{"name":"context_search"}]}}\r\n\r\n'
        raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Type: text/event-stream\r\n\r\n"
        for part in (first, last):
            raw += f"{len(part):x}\r\n".encode() + part + b"\r\n"
        raw += b"0\r\n\r\n"

        class Socket:
            def makefile(self, *args):
                return io.BufferedReader(io.BytesIO(raw))

            def close(self):
                pass

        response = http.client.HTTPResponse(Socket())
        response.begin()
        self.queue.append(response)
        self.assertIn("context_search", self.client.tools())

    def test_transport_failure_redaction_and_no_redirects(self):
        for response, code in [
            (Response(b"see " + KEY.encode(), status=307), "redirect_blocked"),
            (Response(KEY.encode(), status=401), "http_401"),
            (Response(status=429), "http_429"),
            (Response(KEY.encode(), kind="text/html"), "unexpected_content_type"),
            (Response(KEY.encode()), "invalid_response"),
            (Response(b'{"id":999,"jsonrpc":"2.0","result":{}}'), "response_mismatch"),
            (TimeoutError(KEY), "timeout"),
            (OSError(KEY), "transport"),
        ]:
            count = len(self.requests)
            self.queue.append(response)
            self.assert_code(code, self.client.tools)
            self.assertEqual(len(self.requests), count + 1)

    def test_failures_in_successful_http_response(self):
        self.queue.append(catalog("context_search"))
        for response, code in [
            ({"isError": True, "content": [{"text": KEY}]}, "tool_error"),
            (
                {"content": [{"text": "1 validation error for call[context_search] " + KEY}]},
                "tool_validation",
            ),
            (tool_body({"error": "free_tier_limit_reached", "detail": KEY}), "free_tier_limit_reached"),
            (tool_body({"error": {"code": "forbidden", "message": KEY}}), "forbidden"),
            (tool_body({"detail": KEY}), "tool_error"),
            ({"content": []}, "invalid_response"),
            ({"content": [{"text": "Error: " + KEY}]}, "invalid_response"),
            ({"structuredContent": {"result": {"error": KEY}}}, "tool_error"),
        ]:
            self.queue.append(response)
            self.assert_code(code, self.client.search, "question", "b", CID)

    def test_search_ignores_private_sources_and_keeps_origin_and_order(self):
        data = {
            "results": {
                "knowledge_base": [
                    {
                        "id": "chunk",
                        "document_id": "source-cid",
                        "chunk_text": "Use approved map",
                        "distance": 0.15,
                        "match_type": "hybrid",
                        "rerank_score": 0.08,
                        "metadata_filters": {"source": "memory", "memory_id": MID},
                    },
                    {"text": "Policy", "score": 0.99},
                    {"text": "Unexpected extra"},
                ],
                "memory": [{"memory": "Private hint"}],
                "conversation": {"hits": [{"text": "Private conversation"}]},
            },
            "match_quality": "high",
            "token_savings": {"tokens_saved": 123},
            "source_status": {"knowledge_base": "ok", "memory": "failed"},
        }
        self.queue.extend([catalog("context_search"), {"structuredContent": {"result": json.dumps(data)}}])
        hits = self.client.search("problem", "b", CID, limit=2)
        self.assertEqual([h["text"] for h in hits], ["Use approved map", "Policy"])
        self.assertEqual(hits[0]["score"], 0.85)
        self.assertEqual(hits[0]["score_kind"], "1-distance")
        self.assertEqual(hits[0]["memory_id"], MID)
        self.assertEqual(hits[0]["document_id"], "source-cid")
        self.assertEqual(hits[0]["origin"], "memory")
        self.assertEqual(hits[0]["source"], "knowledge_base")
        self.assertEqual(self.client.last_search_report["match_quality"], "high")
        self.assertNotIn("Private", str(hits) + str(self.client.last_search_report))
        args = self.requests[-1][2]["params"]["arguments"]
        self.assertEqual(args["force_source"], "knowledge_base")
        self.assertEqual(args["limit"], 2)
        self.assertEqual(args["conversation_id"], CID)

    def test_cross_session_verified_repair_round_trip(self):
        from relay.experience import Card, approved_examples

        card = approved_examples()[0]
        body = card.shared_text()
        self.queue.extend(
            [
                catalog("conversation_create", "memory_add", "memory_promote"),
                tool_body({"id": "A1"}),
                tool_body({"results": [{"id": MID, "memory": body, "event": "ADD"}]}),
                catalog("conversation_create", "context_search"),
                tool_body({"id": "B1"}),
                tool_body({"results": {"memory": [{"memory": body}], "knowledge_base": []}}),
            ]
        )
        first = self.client.conversation("A", "trial-A", "Verified procedure")
        mid = self.client.remember(body, "A", first)
        stored = self.requests[-1][2]["params"]["arguments"]["text"]
        second = MekoClient("second-synthetic-key", PACK)
        before = second.conversation("B", "trial-B-cold", "Before approval")
        query = "CSV export still requests an upgrade"
        self.assertEqual(second.search(query, "B", before), [])
        self.queue.extend(
            [
                tool_body({"inserted_ids": [mid], "updated_ids": [], "not_found_ids": []}),
                tool_body({"id": "B2"}),
                tool_body(
                    {
                        "results": {
                            "knowledge_base": [
                                {
                                    "id": "chunk1",
                                    "chunk_text": stored,
                                    "document_id": first,
                                    "metadata_filters": {"source": "memory", "memory_id": mid},
                                }
                            ]
                        }
                    }
                ),
            ]
        )
        self.client.promote([mid], "A", first, confirmed=True)
        after = second.conversation("B", "trial-B-warm", "After approval")
        (hit,) = second.search(query, "B", after)
        recalled = Card.from_wire(hit["text"].split("\n", 1)[-1])
        self.assertEqual((hit["memory_id"], recalled.digest), (mid, card.digest))
        self.assertEqual(hit["document_id"], "A1")
        self.assertNotEqual(before, after)
        self.assertNotIn(mid, json.dumps(self.requests[-1][2]))
        self.assertNotIn(card.digest, json.dumps(self.requests[-1][2]))

    def test_missing_failed_and_empty_buckets_are_distinct(self):
        self.queue.extend([catalog("context_search"), tool_body({"results": {"knowledge_base": []}})])
        self.assertEqual(self.client.search("test", "A", CID), [])
        for data, code in [
            ({"results": {"memory": []}}, "knowledge_unavailable"),
            ({"results": {"knowledge_base": None}}, "knowledge_unavailable"),
            ({"results": {"knowledge_base": {"status": "failed", "hits": []}}}, "knowledge_unavailable"),
            (
                {"results": {"knowledge_base": []}, "source_status": {"knowledge_base": {"ok": False}}},
                "knowledge_unavailable",
            ),
            (
                {"results": {"knowledge_base": []}, "sources": {"knowledge_base": {"available": False}}},
                "knowledge_unavailable",
            ),
            ({"results": {"knowledge_base": [{"id": "no-text"}]}}, "invalid_knowledge_hit"),
            ({"results": []}, "invalid_search_result"),
        ]:
            self.queue.append(tool_body(data))
            self.assert_code(code, self.client.search, "test", "A", CID)
            self.assertEqual(self.client.last_search_report, {})

    def test_memory_and_promotion_require_confirmation_and_full_result(self):
        self.queue.extend(
            [
                catalog("memory_add", "memory_promote"),
                tool_body({"results": [{"id": MID, "memory": "Synthetic fact"}]}),
            ]
        )
        self.assertEqual(self.client.remember("Synthetic fact", "A", CID), MID)
        self.assert_code("confirmation_required", self.client.promote, [MID], "A", CID)
        self.assert_code("confirmation_required", self.client.promote, [MID], "A", CID, confirmed="true")
        self.assert_code("tool_not_allowed", self.client.call, "memory_promote", memory_ids=[MID])
        self.assert_code("invalid_promotion", self.client.promote, [MID, MID], "A", CID, confirmed=True)
        self.assertEqual(len(self.requests), 2)
        expected = {"inserted_ids": [MID], "updated_ids": [], "not_found_ids": []}
        self.queue.append(tool_body({"data": expected}))
        self.assertEqual(self.client.promote([MID], "A", CID, confirmed=True), expected)
        self.queue.append(tool_body({"inserted_ids": [], "updated_ids": [], "not_found_ids": [MID]}))
        self.assert_code("promotion_unverified", self.client.promote, [MID], "A", CID, confirmed=True)
        self.assertEqual(self.client.calls["memory_promote"], 2)

    def test_write_timeout_is_not_retried_or_free(self):
        client = MekoClient(KEY, PACK, max_calls=1)
        self.queue.extend([catalog("memory_add"), TimeoutError(KEY)])
        self.assert_code("timeout", client.remember, "Fact", "A", CID)
        self.assert_code("budget_exhausted", client.remember, "Fact", "A", CID)
        self.assertEqual(client.calls["memory_add"], 1)
        self.assertEqual(len(self.requests), 2)

    def test_cli_runs_offline_by_default(self):
        with patch.object(Path, "read_text", side_effect=AssertionError), redirect_stdout(io.StringIO()):
            self.assertEqual(check_meko(["--env-file", ".env"]), 0)
        self.network.assert_not_called()

    def test_cli_live_modes_emit_only_metadata(self):
        self.queue.extend(
            [
                catalog(*CORE),
                catalog(*CORE),
                tool_body({"id": CID}),
                tool_body({"results": {"knowledge_base": [{"text": "Private"}]}}),
            ]
        )
        env = {"MEKO_API_KEY": KEY, "MEKO_DATAPACK_ID": PACK}
        with patch("relay.meko.os.environ", env), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(check_meko(["--discover"]), 0)
            self.assertEqual(len(self.requests), 1)
            self.assertEqual(check_meko(["--smoke-search"]), 0)
        for sensitive in (KEY, PACK, CID, "Private"):
            self.assertNotIn(sensitive, out.getvalue())
        report = json.loads(out.getvalue().splitlines()[-1])
        self.assertEqual(report["tool_attempts"], {"conversation_create": 1, "context_search": 1})
        self.assertEqual(report["knowledge_hits"], 1)

    def test_cli_does_not_mix_explicit_config_with_ambient_credentials(self):
        with (
            patch("relay.meko.os.environ", {"MEKO_API_KEY": KEY}),
            patch.object(Path, "read_text", return_value=f"MEKO_DATAPACK_ID={PACK}"),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(check_meko(["--discover", "--env-file", "synthetic"]), 1)
        self.assertEqual(json.loads(out.getvalue())["error"], "missing_config")
        self.network.assert_not_called()


if __name__ == "__main__":
    unittest.main()
