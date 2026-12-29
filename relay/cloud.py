"""Explicit live Meko integration. Credentials never cross the server boundary."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .cases import ROOT
from .engine import Matches
from .experience import LESSONS, Card, teach, validate
from .meko import MekoClient, MekoError
from .retrieval import canonical_query
from .telemetry import build_message, message_receipt

STORE = ROOT / ".local"
REGISTRY = STORE / "approvals.json"
QUERY = "CSV export missing from upgrade. Entitlement summary lists ten features. Read the full list?"


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path | None = None, *, budget=12, timeout=9) -> MekoClient:
    from tools.check_meko import _client

    client = _client(path or ROOT / ".env", budget=budget)
    client.timeout = timeout
    return client


def discover(*, budget=12, timeout=8, attempts=1):
    """Before timing trials, retry only read-only tool negotiation. No tool has run."""
    if not 1 <= attempts <= 6:
        raise ValueError("Expected between 1 and 6 discovery attempts")
    client = connect(budget=budget, timeout=timeout)
    for i in range(attempts):
        try:
            client.tools()
            return client
        except MekoError as exc:
            client.close()
            if client.calls or exc.code not in ("timeout", "transport") or i + 1 == attempts:
                raise
    raise MekoError("transport")


def load_registry(client: MekoClient, path=REGISTRY):
    if not path.exists():
        return {}
    records = json.loads(path.read_text(encoding="utf-8"))
    if records.get("datapack") != client.datapack_id:
        raise MekoError("datapack_mismatch")
    return records["approved"]


def register(client: MekoClient, receipts: dict[str, str], path=REGISTRY):
    """Record promoted memory IDs and exact digests, never the procedure body."""
    existing = load_registry(client, path)
    for mid, digest in receipts.items():
        if existing.get(mid, digest) != digest:
            raise MekoError("registry_conflict")
        existing[mid] = digest
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"datapack": client.datapack_id, "approved": existing}, indent=2), encoding="utf8"
    )
    tmp.replace(path)


def verified_hits(hits: list[dict], registry: dict[str, str]):
    cards = []
    invalid = 0
    seen = set()
    for h in hits:
        original = h.get("memory_id")
        if not (
            h.get("source") == "knowledge_base"
            and h.get("origin") == "memory"
            and isinstance(original, str)
            and original in registry
        ):
            invalid += 1
            continue
        try:
            card = Card.from_wire(h["text"].split("\n", 1)[1])
            exact = card.shared_text() == h["text"] and card.digest == registry[original]
            if not exact or card.key not in LESSONS or not validate(card, all_results=False)["passed"]:
                invalid += 1
                continue
        except (AttributeError, KeyError, ValueError, TypeError, IndexError):
            invalid += 1
            continue
        if original not in seen:
            cards.append(card)
            seen.add(original)
    return cards, invalid


class CloudSession:
    """A ticket-scoped reader. Only reviewed knowledge is transported to the policy."""

    def __init__(self, client: MekoClient, agent="relay-tier-two", *, registry=None, broad=False):
        self.client = client
        self.agent = agent
        self.registry = registry if registry is not None else load_registry(client)
        self.cid = None
        self.broad = broad

    def __call__(self, text: str) -> Matches:
        self.cid = None
        query = canonical_query(text)
        if not query:
            return Matches([], {"backend": "meko", "method": "skipped", "reason": "no_topic"})
        self.cid = self.client.conversation(
            self.agent, "relay-" + uuid.uuid4().hex, "Relay | Synthetic support case"
        )
        evidence = {
            "backend": "meko",
            "method": "knowledgebase_search",
            "terms": query,
            "trace": self.cid[:8],
        }
        if self.broad:
            hits = self.client.search(query, self.agent, self.cid, limit=5)
            cards, invalid = verified_hits(hits, self.registry)
            evidence.update(
                {
                    "context_matches": len(cards),
                    "context_discarded": invalid,
                    "band": self.client.last_search_report.get("match_quality"),
                }
            )
            if cards:
                return Matches(cards, {**evidence, "method": "context_search", "discarded": invalid})
        hits = self.client.knowledge(query, self.agent, self.cid, limit=5)
        cards, invalid = verified_hits(hits, self.registry)
        return Matches(cards, {**evidence, "discarded": invalid, "hits": len(hits)})

    def _save(self, result, expert=None):
        if not self.cid:
            return {"saved": False, "error": "not_searched"}
        fields = build_message(result, expert=expert, approved=self.registry)
        record = self.client.call(
            "conversation_add_message",
            conversation_id=self.cid,
            agent_id=self.agent,
            **fields,
            seed=self.cid + ("-end" if expert is None else "-specialist"),
        )
        receipt = message_receipt(record)
        if expert is not None:
            return receipt
        receipt["usage_recorded"] = False
        m = result["metrics"]
        if m["calls"] and receipt["saved"]:
            supported = (
                self.client.tools().get("track_token_usage", {}).get("inputSchema", {}).get("properties", {})
            )
            extra = {"message_id": record["message_id"]} if "message_id" in supported else {}
            try:
                stats = self.client.call(
                    "track_token_usage",
                    conversation_id=self.cid,
                    name="relay-llm",
                    model="Qwen3.5-4B-Q4_K_M",
                    input_tokens=m["input"],
                    output_tokens=m["output"],
                    total_tokens=m["input"] + m["output"],
                    **extra,
                )
                receipt["usage_recorded"] = stats.get("recorded") is True
            except MekoError as exc:
                # Keep the confirmed message receipt distinct from an uncertain usage upload.
                receipt["usage_error"] = exc.code
        return receipt

    def log(self, result: dict):
        return self._save(result)

    def log_expert(self, result: dict, expert: dict):
        """Save a distinct scripted escalation in the same conversation, without double charging usage."""
        return self._save(result, expert=expert)

    def readback(self, result: dict, expert: dict | None = None) -> bool:
        """Read our own last synthetic session and return only a match flag."""
        if not self.cid:
            return False
        expected = build_message(result, expert=expert, approved=self.registry)
        response = self.client.call(
            "conversation_get", agent_id=self.agent, conversation_id=self.cid, include_messages=True, limit=10
        )
        body = response.get("data", response)
        if not isinstance(body, dict):
            return False
        messages = body.get("messages")
        if not isinstance(messages, list):
            return False
        for message in messages:
            if not isinstance(message, dict):
                continue
            meta = message.get("metadata")
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except ValueError:
                    continue
            if (
                message.get("input") == expected["input"]
                and message.get("output") == expected["output"]
                and message.get("plan") == expected["plan"]
                and type(meta) is dict
                and all(meta.get(k) == v for k, v in expected["metadata"].items())
            ):
                return True
        return False


def stage(client: MekoClient, path: Path):
    if path.exists():
        raise ValueError("Refusing to duplicate an existing review")
    path.parent.mkdir(exist_ok=True, parents=True)
    path.touch(exist_ok=False)
    state = {"datapack": client.datapack_id, "agent": "relay-review", "cards": []}
    path.write_text(json.dumps(state), encoding="utf-8")
    cid = client.conversation(state["agent"], "relay-review-" + uuid.uuid4().hex, "Relay | Expert review")
    state["conversation"] = cid
    path.write_text(json.dumps(state))
    for lesson in LESSONS.values():
        card, _ = teach(lesson)
        if not validate(card)["passed"]:
            raise MekoError("validation_failed")
        mid = client.remember(card.shared_text(), state["agent"], cid)
        state["cards"].append({"key": card.key, "digest": card.digest, "mid": mid})
        path.write_text(json.dumps(state))


def verify_review(client: MekoClient, path: Path):
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise MekoError("incomplete_or_wrong_review") from None
    entries = state.get("cards") if isinstance(state, dict) else None
    if (
        not isinstance(entries, list)
        or state.get("datapack") != client.datapack_id
        or state.get("agent") != "relay-review"
        or not isinstance(state.get("conversation"), str)
        or not state["conversation"].strip()
        or not all(
            isinstance(r, dict) and all(isinstance(r.get(k), str) and r[k].strip() for k in ("mid", "digest"))
            for r in entries
        )
        or [r.get("key") for r in entries] != list(LESSONS)
        or len({r["mid"] for r in entries}) != len(LESSONS)
    ):
        raise MekoError("incomplete_or_wrong_review")
    cards = []
    for r in state["cards"]:
        card, _ = teach(LESSONS[r["key"]])
        row = client.call(
            "memory_get_by_id",
            conversation_id=state["conversation"],
            agent_id=state["agent"],
            memory_id=r["mid"],
        )
        if (
            row.get("id") != r["mid"]
            or row.get("memory") != card.shared_text()
            or card.digest != r["digest"]
            or not validate(card)["passed"]
        ):
            raise MekoError("mismatched_memory")
        cards.append(card)
    return state, cards


def approve(client: MekoClient, path: Path, *, confirmed: list[str]):
    """Move reviewed candidates once, fail closed after uncertain delivery."""
    sent = path.with_suffix(".sent")
    if sent.exists():
        raise MekoError("check_existing_approval")
    state, cards = verify_review(client, path)
    if confirmed != [x.digest for x in cards]:
        raise MekoError("confirmation_required")
    ids = [r["mid"] for r in state["cards"]]
    existing = load_registry(client)
    for mid, digest in zip(ids, confirmed):
        if mid in existing and existing[mid] != digest:
            raise MekoError("registry_conflict")
    if existing:
        raise MekoError("review_already_exists")
    sent.touch(exist_ok=False)
    client.promote(ids, state["agent"], state["conversation"], confirmed=True)
    register(client, dict(zip(ids, confirmed)))


SNAPSHOT = STORE / "shared.json"


def save_snapshot(client: MekoClient, promoted: list[dict], path=SNAPSHOT, *, registry=None):
    """Keep just reviewed content. Drop identity fields included by memory_get_all."""
    registry = registry if registry is not None else load_registry(client)
    hits = [
        {"memory_id": x.get("id"), "origin": "memory", "source": "knowledge_base", "text": x.get("data")}
        for x in promoted
        if isinstance(x, dict) and x.get("id") in registry
    ]
    cards, invalid = verified_hits(hits, registry)
    if invalid or len(hits) != len(registry) or len(cards) != len(registry) or not cards:
        raise MekoError("incomplete_snapshot")
    payload = {"synced": timestamp(), "datapack": client.datapack_id, "promoted": hits}
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf8")
    tmp.replace(path)
    return cards


def read_snapshot(client: MekoClient, path=SNAPSHOT, *, registry=None):
    try:
        payload = json.loads(path.read_text(encoding="utf8"))
        synced = datetime.fromisoformat(payload["synced"])
        if (
            synced.tzinfo is None
            or not isinstance(payload["promoted"], list)
            or not all(isinstance(r, dict) for r in payload["promoted"])
        ):
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise MekoError("untrusted_snapshot") from None
    if payload.get("datapack") != client.datapack_id:
        raise MekoError("datapack_mismatch")
    registry = registry if registry is not None else load_registry(client)
    cards, invalid = verified_hits(payload["promoted"], registry)
    if invalid or not cards or len(payload["promoted"]) != len(registry) or len(cards) != len(registry):
        raise MekoError("untrusted_snapshot")
    return cards, payload["synced"]


def sync_snapshot(client: MekoClient):
    aid = "relay-snapshot"
    cid = client.conversation(aid, "relay-sync-" + uuid.uuid4().hex, "Refresh reviewed procedures")
    data = client.call("memory_get_all", agent_id=aid, conversation_id=cid, promoted=True)
    if data.get("total_pages", 1) > 1:
        raise MekoError("additional_pages")
    return save_snapshot(client, data.get("promoted_memories", []))
