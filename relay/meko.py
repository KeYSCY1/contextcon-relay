"""Synchronous Meko Cloud connector for one explicitly configured datapack.

Only trusted application code calls this module. Never expose call() as a tool
to the model. No credential discovery outside the process, no redirects, no
automatic retry of a possibly committed write. One client per worker.
"""

from __future__ import annotations

import http.client
import json
import math
import os
import ssl
import time
from collections import Counter
from typing import Any

_HOST = "mcp.mekodata.ai"
_APP = {"name": "relay-contextcon", "version": "0.1"}
_MODERN = "2026-07-28"
_LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
_MAX_BYTES = 10 * 1024 * 1024

# No account administration, destructive operations, sharing or AMP provisioning.
# The one irreversible operation has a separate, explicitly confirmed entry point.
_ALLOWED = frozenset(
    {
        "datapack_describe",
        "conversation_create",
        "conversation_add_message",
        "conversation_get",
        "conversation_list",
        "context_search",
        "memory_add",
        "memory_search",
        "memory_get_all",
        "memory_get_by_id",
        "knowledgebase_search",
        "knowledgebase_upload_document",
        "knowledgebase_document_status",
        "track_token_usage",
        "selflearning_status",
        "selflearning_shortfalls",
        "selflearning_query_log",
        "selflearning_verify",
        "artifact_put",
        "artifact_get",
    }
)


class MekoError(RuntimeError):
    """Stable local error codes. Never include server text, arguments or headers."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(f"Meko: {code}")


def _json_object(raw: bytes | str) -> dict:
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise MekoError("invalid_response") from None
    if not isinstance(body, dict):
        raise MekoError("invalid_response")
    return body


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _problem(payload: dict) -> None:
    err = payload.get("error")
    if not err and payload.get("status") not in ("error", "failed") and not payload.get("detail"):
        return
    code = err.get("code") if isinstance(err, dict) else payload.get("code") or err
    if isinstance(code, str) and code.lower() in {
        "free_tier_limit_reached",
        "read_only_access",
        "forbidden",
        "not_found",
        "datapack_access_denied",
        "insufficient_scope",
        "pat_rate_limited",
        "rate_limited",
        "limit_reached",
        "conversation_id_required",
        "agent_id_mismatch",
    }:
        raise MekoError(code.lower())
    raise MekoError("tool_error")


def _tool_response(result: dict) -> dict:
    # Meko may wrap the same JSON twice. Prefer structuredContent, but also
    # handle its {"result": "..."} wrapper and FastMCP text-only responses.
    if result.get("isError"):
        raise MekoError("tool_error")
    payload = result.get("structuredContent")
    if isinstance(payload, dict) and set(payload) == {"result"}:
        payload = payload["result"]
    if payload is None:
        blocks = result.get("content")
        if not isinstance(blocks, list):
            raise MekoError("missing_content")
        payload = "".join(b["text"] for b in blocks if isinstance(b, dict) and isinstance(b.get("text"), str))
    if isinstance(payload, str):
        if "validation error" in payload[:100].lower() and not payload.lstrip().startswith("{"):
            raise MekoError("tool_validation")
        payload = _json_object(payload)
    if not isinstance(payload, dict):
        raise MekoError("invalid_response")
    _problem(payload)
    return payload


def _read_reply(response: http.client.HTTPResponse, timeout: float) -> dict:
    kind = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
    if kind == "application/json":
        data = response.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES:
            raise MekoError("response_too_large")
        return _json_object(data)
    if kind != "text/event-stream":
        raise MekoError("unexpected_content_type")

    # Read only through the final message. An SSE stream may stay open after it.
    deadline = time.monotonic() + timeout
    remaining = _MAX_BYTES
    event: list[bytes] = []
    while time.monotonic() < deadline:
        line = response.readline(remaining + 1)
        if not line:
            raise MekoError("incomplete_stream")
        remaining -= len(line)
        if remaining < 0:
            raise MekoError("response_too_large")
        line = line.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            event.append(line[5:].removeprefix(b" "))
        elif not line and event:
            data = b"\n".join(event)
            event.clear()
            if not data.strip():
                continue
            msg = _json_object(data)
            if "id" in msg or "error" in msg:
                return msg
    raise MekoError("stream_timeout")


def _legacy_only(response: http.client.HTTPResponse) -> bool:
    """Inspect only a rejected initial tools/list. Never replay a tool call."""
    try:
        err = _json_object(response.read(8192)).get("error")
    except MekoError:
        return True
    return not isinstance(err, dict) or err.get("code") not in (-32020, -32021, -32022)


def _encode_declared_json(tool: dict, args: dict) -> None:
    """Honor JSON string fields only when the discovered schema requires them.

    Some deployments declare metadata as a string, some as an object. This
    happens before making the call, so a write is never retried to guess types.
    """
    schema = tool.get("inputSchema")
    if not isinstance(schema, dict) or not isinstance(schema.get("properties"), dict):
        return
    for name in ("metadata", "messages", "memory_ids", "plan"):
        prop = schema["properties"].get(name)
        if not isinstance(args.get(name), (list, dict)) or not isinstance(prop, dict):
            continue
        kind = prop.get("type")
        choices = prop.get("anyOf")
        if not kind and isinstance(choices, list) and all(isinstance(c, dict) for c in choices):
            kind = [c.get("type") for c in choices]
        if kind == "string" or kind in (["string", "null"], ["null", "string"]):
            try:
                args[name] = json.dumps(args[name], allow_nan=False, ensure_ascii=False)
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise MekoError("invalid_payload") from None


class MekoClient:
    """A small Streamable HTTP client for the fixed, authenticated Meko endpoint."""

    def __init__(self, api_key: str, datapack_id: str, *, timeout: float = 20, max_calls: int | None = None):
        if not _text(api_key) or not _text(datapack_id):
            raise MekoError("missing_config")
        if not all("!" <= c <= "~" for c in api_key + datapack_id):
            raise MekoError("invalid_config")
        if not (0 < timeout <= 300) or (max_calls is not None and max_calls < 0):
            raise MekoError("invalid_config")
        self._key = api_key
        self.datapack_id = datapack_id
        self.timeout = timeout
        self.max_calls = max_calls
        self.calls: Counter[str] = Counter()
        self.last_search_report: dict[str, Any] = {}
        self._version = _MODERN
        self._session: str | None = None
        self._sequence = 0
        self._catalog: dict[str, dict] | None = None
        self._keep: http.client.HTTPSConnection | None = None
        self._idle = 0.0

    def close(self):
        if self._keep is not None:
            self._keep.close()
            self._keep = None

    def _release(self, conn, res):
        """Reuse a cleanly framed response only. An open SSE stream is expendable."""
        sock = getattr(conn, "sock", None)
        if sock is None or res.will_close:
            return
        try:
            sock.settimeout(0.25)
            if not res.isclosed():
                res.read(4096)
            if res.isclosed():
                sock.settimeout(self.timeout)
                self._keep = conn
                self._idle = time.monotonic()
        except (OSError, http.client.HTTPException):
            # The complete JSON-RPC reply was already read.
            pass

    @classmethod
    def from_env(cls, *, timeout: float = 20, max_calls: int | None = None) -> MekoClient:
        return cls(
            os.environ.get("MEKO_API_KEY", ""),
            os.environ.get("MEKO_DATAPACK_ID", ""),
            timeout=timeout,
            max_calls=max_calls,
        )

    @property
    def protocol_version(self) -> str | None:
        return self._version if self._catalog is not None else None

    def _rpc(self, method: str, params: dict, *, first_page: bool = False) -> dict:
        self._sequence += 1
        req_id = self._sequence
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
        headers = {
            "Authorization": f"Bearer {self._key}",
            "User-Agent": "relay-contextcon/0.1",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        notification = method == "notifications/initialized"
        if not notification:
            body["id"] = req_id
        if method != "initialize":
            headers["MCP-Protocol-Version"] = self._version
        if self._version == _MODERN:
            headers["Mcp-Method"] = method
            if method == "tools/call":
                headers["Mcp-Name"] = params["name"]
            body["params"] = {
                **params,
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": self._version,
                    "io.modelcontextprotocol/clientInfo": _APP,
                    "io.modelcontextprotocol/clientCapabilities": {},
                },
            }
        elif self._session:
            headers["Mcp-Session-Id"] = self._session

        # http.client doesn't automatically follow Location or retry a POST.
        if self._keep and time.monotonic() - self._idle > 12:
            self.close()
        conn = self._keep or http.client.HTTPSConnection(_HOST, timeout=self.timeout)
        reuse = bool(self._keep)
        self._keep = None
        try:
            encoded = json.dumps(body, allow_nan=False, ensure_ascii=False).encode("utf-8")
            # Some routes drop the initial TLS handshake. A new socket is safe
            # only before HTTP bytes are sent. Never retry a request() failure.
            for attempt in range(0 if reuse else 3):
                try:
                    conn.connect()
                    break
                except ssl.SSLCertVerificationError:
                    raise
                except OSError:
                    if attempt == 2:
                        raise
                    conn.close()
                    time.sleep(0.3 * (attempt + 1))
                    conn = http.client.HTTPSConnection(_HOST, timeout=self.timeout)
            conn.request("POST", "/mcp", encoded, headers)
            with conn.getresponse() as res:
                if 300 <= res.status < 400:
                    raise MekoError("redirect_blocked")
                if first_page and res.status == 400 and _legacy_only(res):
                    self._release(conn, res)
                    raise MekoError("legacy_handshake_required")
                if not 200 <= res.status < 300:
                    if self._session and res.status == 404:
                        self._session, self._catalog, self._version = None, None, _MODERN
                        raise MekoError("session_expired")
                    raise MekoError(f"http_{res.status}")
                if notification:
                    self._release(conn, res)
                    return {}
                envelope = _read_reply(res, self.timeout)
                if method == "initialize":
                    self._session = res.getheader("Mcp-Session-Id")
                    if self._session and not all("!" <= c <= "~" for c in self._session):
                        raise MekoError("invalid_session")
                self._release(conn, res)
        except TimeoutError:
            raise MekoError("timeout") from None
        except (OSError, http.client.HTTPException):
            raise MekoError("transport") from None
        except (ValueError, TypeError, RecursionError, OverflowError):
            raise MekoError("invalid_payload") from None
        finally:
            if self._keep is not conn:
                conn.close()
        if envelope.get("jsonrpc") != "2.0" or envelope.get("id") != req_id:
            raise MekoError("response_mismatch")
        if "error" in envelope:
            raise MekoError("rpc_error")
        if not isinstance(envelope.get("result"), dict):
            raise MekoError("invalid_response")
        return envelope["result"]

    def _initialize_legacy(self) -> None:
        self._version, self._session = _LEGACY[0], None
        info = self._rpc(
            "initialize", {"clientInfo": _APP, "protocolVersion": self._version, "capabilities": {}}
        )
        if info.get("protocolVersion") not in _LEGACY:
            raise MekoError("unsupported_protocol")
        self._version = info["protocolVersion"]
        self._rpc("notifications/initialized", {})

    def tools(self) -> dict[str, dict]:
        if self._catalog is not None:
            return dict(self._catalog)
        self._version, self._session = _MODERN, None
        try:
            page = self._rpc("tools/list", {}, first_page=True)
        except MekoError as exc:
            if exc.code != "legacy_handshake_required":
                raise
            self._initialize_legacy()
            page = self._rpc("tools/list", {})
        catalog: dict[str, dict] = {}
        seen: set[str] = set()
        while True:
            items = page.get("tools")
            if not isinstance(items, list):
                raise MekoError("invalid_tool_list")
            for tool in items:
                if not isinstance(tool, dict) or not _text(tool.get("name")):
                    raise MekoError("invalid_tool_list")
                catalog[tool["name"]] = tool
            cursor = page.get("nextCursor")
            if not cursor:
                break
            if not _text(cursor) or cursor in seen or len(seen) >= 20:
                raise MekoError("invalid_tool_cursor")
            seen.add(cursor)
            page = self._rpc("tools/list", {"cursor": cursor})
        self._catalog = catalog
        return dict(catalog)

    def call(self, tool_name: str, **arguments: Any) -> dict:
        """Call a scoped tool. Promotion is available only through promote()."""
        if tool_name not in _ALLOWED:
            raise MekoError("tool_not_allowed")
        return self._call(tool_name, arguments)

    def _call(self, name: str, arguments: dict) -> dict:
        if arguments.get("datapack_id", self.datapack_id) != self.datapack_id:
            raise MekoError("datapack_mismatch")
        if self.max_calls is not None and self.calls.total() >= self.max_calls:
            raise MekoError("budget_exhausted")
        tool = self.tools().get(name)
        if tool is None:
            raise MekoError("tool_unavailable")
        args = {**arguments, "datapack_id": self.datapack_id}
        _encode_declared_json(tool, args)
        self.calls[name] += 1  # count attempts, including timeouts that might have committed
        return _tool_response(self._rpc("tools/call", {"name": name, "arguments": args}))

    def conversation(self, agent_id: str, session_id: str, title: str) -> str:
        if not all(map(_text, (agent_id, session_id, title))):
            raise MekoError("invalid_conversation")
        data = self.call("conversation_create", agent_id=agent_id, session_id=session_id, title=title)
        cid = data.get("id") or data.get("conversation_id")
        if not _text(cid):
            raise MekoError("missing_conversation_id")
        return cid

    def search(self, query: str, agent_id: str, conversation_id: str, limit: int = 5) -> list[dict]:
        """Recall only the knowledge bucket. Authorization checks stay in the application."""
        self.last_search_report = {}
        if not all(map(_text, (query, agent_id, conversation_id))) or type(limit) is not int or limit < 1:
            raise MekoError("invalid_search")
        data = self.call(
            "context_search",
            query=query,
            agent_id=agent_id,
            conversation_id=conversation_id,
            force_source="knowledge_base",
            limit=limit,
        )
        rows = _knowledge_rows(data)
        hits = [_hit(item) for item in rows[:limit]]
        # These are retrieval estimates, never actual model usage or confidence in a fix.
        self.last_search_report = {
            "match_quality": data.get("match_quality"),
            "token_savings": data.get("token_savings"),
            "source": "knowledge_base",
            "count": len(hits),
        }
        return hits

    def remember(self, text: str, agent_id: str, conversation_id: str) -> str:
        """Write a single fact, not an extractable chat turn. Never retry blindly."""
        if not all(map(_text, (text, agent_id, conversation_id))):
            raise MekoError("invalid_memory")
        result = self.call("memory_add", text=text, agent_id=agent_id, conversation_id=conversation_id)
        rows = result.get("results", [result])
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise MekoError("unexpected_memory_result")
        mid = rows[0].get("id") or rows[0].get("memory_id")
        if not _text(mid):
            raise MekoError("missing_memory_id")
        return mid

    def knowledge(self, query: str, agent_id: str, conversation_id: str, limit: int = 5) -> list[dict]:
        """Directly verify shared knowledge if broad recall is weak or missing."""
        if not all(map(_text, (query, agent_id, conversation_id))) or type(limit) is not int or limit < 1:
            raise MekoError("invalid_search")
        data = self.call(
            "knowledgebase_search",
            query=query,
            agent_id=agent_id,
            conversation_id=conversation_id,
            limit=limit,
        )
        if not isinstance(data.get("results"), list):
            raise MekoError("invalid_knowledge_response")
        return [_hit(x) for x in data["results"][:limit]]

    def promote(
        self, memory_ids: list[str], agent_id: str, conversation_id: str, *, confirmed: bool = False
    ) -> dict:
        """Use only after the exact content, scope and private removal were confirmed."""
        if confirmed is not True:
            raise MekoError("confirmation_required")
        if (
            not isinstance(memory_ids, list)
            or not memory_ids
            or not all(map(_text, [*memory_ids, agent_id, conversation_id]))
            or len(memory_ids) != len(set(memory_ids))
        ):
            raise MekoError("invalid_promotion")
        result = self._call(
            "memory_promote",
            {
                "memory_ids": memory_ids,
                "agent_id": agent_id,
                "conversation_id": conversation_id,
            },
        )
        data = result.get("data", result)
        if not isinstance(data, dict):
            raise MekoError("invalid_promotion_result")
        inserted, updated = data.get("inserted_ids", []), data.get("updated_ids", [])
        if not (
            isinstance(inserted, list) and isinstance(updated, list) and all(map(_text, inserted + updated))
        ):
            raise MekoError("invalid_promotion_result")
        if data.get("not_found_ids") or set(inserted + updated) != set(memory_ids):
            # Some ids may have moved. Reconcile server state before retrying any id.
            raise MekoError("promotion_unverified")
        return data


def _knowledge_rows(data: dict) -> list:
    results = data.get("results")
    if not isinstance(results, dict):
        raise MekoError("invalid_search_result")
    for container in (data, results):
        for name in ("source_status", "source_statuses", "sources"):
            statuses = container.get(name)
            if isinstance(statuses, dict) and "knowledge_base" in statuses:
                _source_ok(statuses["knowledge_base"])
    rows = results.get("knowledge_base")
    if isinstance(rows, dict):
        _source_ok(rows)
        rows = rows.get("hits", rows.get("results"))
    if not isinstance(rows, list):
        # Null means this source was not available or not searched, not zero matches.
        raise MekoError("knowledge_unavailable")
    return rows


def _source_ok(status: Any) -> None:
    if isinstance(status, dict):
        if (
            status.get("error")
            or status.get("ok") is False
            or status.get("searched") is False
            or status.get("success") is False
            or status.get("available") is False
        ):
            raise MekoError("knowledge_unavailable")
        status = status.get("status", status.get("ok", True))
    if status is True or (
        isinstance(status, str)
        and status.lower() in {"ok", "success", "completed", "searched", "empty", "no_results", "no_match"}
    ):
        return
    raise MekoError("knowledge_unavailable")


def _hit(item: Any) -> dict:
    if not isinstance(item, dict):
        raise MekoError("invalid_knowledge_hit")
    text = next((item[k] for k in ("chunk_text", "text", "content", "memory") if _text(item.get(k))), None)
    if text is None:
        raise MekoError("invalid_knowledge_hit")
    meta = item.get("metadata_filters") or item.get("metadata") or {}
    if not isinstance(meta, dict):
        raise MekoError("invalid_knowledge_hit")
    # Preserve Meko's order. Hybrid rank and cosine similarity are not interchangeable.
    score = kind = None
    for key in ("score", "distance", "rerank_score"):
        value = item.get(key)
        if type(value) in (int, float) and math.isfinite(value):
            score = float(1 - value if key == "distance" else value)
            kind = "1-distance" if key == "distance" else key
            break
    return {
        "text": text,
        "source": "knowledge_base",
        "score": score,
        "score_kind": kind,
        "id": item.get("id") or item.get("chunk_id"),
        "document_id": item.get("document_id"),
        "origin": meta.get("source"),
        "memory_id": meta.get("memory_id") or item.get("memory_id"),
        "match_type": item.get("match_type"),
    }
