"""Read-only provenance for reviewed procedures. History never grants authority.

Only public synthetic topic names leave. Only an exact stored project summary
for a retrieved and separately approved card can contribute to a count. No
customer, account, session ID, message text or search ranking goes to the desk.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from uuid import UUID, uuid4

from .cloud import load_registry, verified_hits
from .meko import MekoError, _hit, _knowledge_rows, _source_ok

_AGENT = "relay-resolution-review"
_AGENTS = frozenset({"relay-willow", "relay-cedar", "relay-tier-two", "relay-desk"})
_SUPPORT = "Relay | Synthetic support case"
_TOPICS = {
    "export": ("verified_repair", "exported", "original_export", "ledger", "resync"),
    "digest": ("verified_resume", "next_slot", "next_sandbox_slot", "schedule", "resume"),
}
_QUERIES = {"export": "upgrade workspace export csv", "digest": "daily digest resume"}
READ_LIMIT = 4


def _id(value):
    # The list and message endpoints use hex, while search uses dashed UUIDs.
    if isinstance(value, str) and re.fullmatch(
        r"[0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value
    ):
        return UUID(value).hex
    return None


def _body(response):
    data = response.get("data", response)
    return data if type(data) is dict else {}


def _sessions(response):
    """Keep the originating agent too. Only contact a listed project session."""
    rows = _body(response).get("conversations")
    if type(rows) is not list:
        raise MekoError("sessions_unavailable")
    valid = {}
    duplicates = set()
    for r in rows[:100]:
        if type(r) is not dict:
            continue
        cid = _id(r.get("id"))
        agent = r.get("agent_id")
        if not cid:
            continue
        if cid in valid:
            duplicates.add(cid)
        valid[cid] = agent if r.get("title") == _SUPPORT and type(agent) is str and agent in _AGENTS else None
    return {k: v for k, v in valid.items() if v and k not in duplicates}


def _rows(data, name):
    results = data.get("results")
    if type(results) is not dict:
        return None
    try:
        if name == "knowledge_base":
            rows = _knowledge_rows(data)
        else:
            for part in (data, results):
                for label in ("source_status", "source_statuses", "sources"):
                    statuses = part.get(label)
                    if isinstance(statuses, dict) and name in statuses:
                        _source_ok(statuses[name])
            rows = results.get(name)
            if isinstance(rows, dict):
                _source_ok(rows)
                rows = rows.get("hits", rows.get("results"))
        return rows[:10] if type(rows) is list else None
    except MekoError:
        return None


def _labels(topic):
    outcome, reason, check, _, _ = _TOPICS[topic]
    return (
        f"Synthetic report support request ({topic}).",
        f"Automatic support ended with {outcome} ({reason}). Customer check {check}.",
    )


def _valid_plan(plan, read, write):
    if type(plan) is not list or not 9 <= len(plan) <= 16:
        return False
    if plan[:3] != ["triage", "search", "account"] or plan[-4:] != [
        "consent",
        write,
        "verify",
        "disposition",
    ]:
        return False
    middle = plan[3:-4]
    return (
        middle[-1] == "evaluate" and middle.count(read) == 1 and all(x in (read, "evaluate") for x in middle)
    )


def _evidence(data, *, agent, cid, mid, topic, cards):
    body = _body(data)
    messages = body.get("messages")
    if (
        body.get("title") != _SUPPORT
        or body.get("agent_id") != agent
        or _id(body.get("id")) != cid
        or type(messages) is not list
    ):
        return None
    matching = [m for m in messages if type(m) is dict and _id(m.get("message_id")) == mid]
    if len(matching) != 1:
        return None
    message = matching[0]
    if _id(message.get("conversation_id")) != cid:
        return None
    if (message.get("input"), message.get("output")) != _labels(topic):
        return None
    meta = message.get("metadata")
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except (ValueError, RecursionError):
            return None
    if type(meta) is not dict or meta.get("sandbox") is not True:
        return None
    outcome, reason, check, read, write = _TOPICS[topic]
    if not _valid_plan(message.get("plan"), read, write):
        return None
    for card in cards:
        expected = {
            "outcome": outcome,
            "procedure": card.key,
            "sandbox": True,
            "phase": "auto",
            "source": "meko",
            "revision": card.digest[:12],
            "retest": check,
            "reason": reason,
        }
        if card.action == write and card.read == read and meta == expected:
            return card.key
    return None


def inspect(client, topic, *, verified_only=False):
    """Three-source lookup, plus direct knowledge search and bounded readback."""
    if topic not in _TOPICS:
        raise ValueError("Unknown public support topic")
    registry = load_registry(client)
    if not registry:
        raise MekoError("empty_registry")
    cid = client.conversation(_AGENT, "review-" + uuid4().hex, "Relay | Synthetic resolution lookup")
    scope = {"conversation_id": cid, "agent_id": _AGENT}
    question, answer = _labels(topic)
    # The optional target is identical for all callers of a topic, including
    # ineligible and withdrawn cases. No expected diagnosis or procedure label.
    query = question
    if verified_only:
        query += " Automatic support ended with " + _TOPICS[topic][0]
    reply = client.call("context_search", **scope, query=query, force_source="auto", limit=5)
    groups = {name: _rows(reply, name) for name in ("conversation", "knowledge_base", "memory")}
    stats = {k: None if v is None else len(v) for k, v in groups.items()}
    broad = []
    for row in groups["knowledge_base"] or []:
        try:
            broad.append(_hit(row))
        except MekoError:
            continue
    approved, _ = verified_hits(broad, registry)
    direct = client.knowledge(_QUERIES[topic], _AGENT, cid, limit=5)
    confirmed, _ = verified_hits(direct, registry)
    cards = list({c.digest: c for c in [*approved, *confirmed]}.values())
    hits = groups["conversation"] or []
    sessions = _sessions(client.call("conversation_list", **scope, limit=100)) if hits else {}
    known, checked, errors, candidates = set(), 0, 0, []
    for h in hits:
        if type(h) is not dict:
            continue
        old, mid = _id(h.get("conversation_id")), _id(h.get("message_id"))
        content = h.get("content")
        if old not in sessions or old == _id(cid) or not mid or (old, mid) in known:
            continue
        known.add((old, mid))
        if type(content) is str and question in content and answer in content:
            candidates.append((old, mid))
    counted = Counter()
    for old, mid in candidates[:READ_LIMIT] if cards else []:
        checked += 1
        try:
            agent = sessions[old]
            raw = client.call(
                "conversation_get", agent_id=agent, conversation_id=old, include_messages=True, limit=10
            )
        except MekoError:
            errors += 1
            continue
        key = _evidence(raw, agent=agent, cid=old, mid=mid, topic=topic, cards=cards)
        if key:
            counted[key] += 1
    return cards, {
        "topic": topic,
        "sources": stats,
        "approved_unified": len(approved),
        "approved_direct": len(confirmed),
        "project_matches": len(known),
        "success_candidates": len(candidates),
        "read_attempts": checked,
        "read_errors": errors,
        "confirmed": sum(counted.values()),
        "by_fix": dict(counted),
    }
