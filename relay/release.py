"""Reproducible, content-addressed review evidence across agents.

Only aggregates from a fresh local development replay are allowed out.
The resulting artifact can never add a procedure, change eligibility or authorize
a write. Reading it is an independent verification of an existing release.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from .cases import load_cases
from .cloud import STORE, load_registry, timestamp
from .demo import memory_lesson
from .engine import index, run
from .experience import LESSONS, Card, approved_examples
from .grader import grade
from .ledger import Store
from .meko import MekoError

RECEIPT = STORE / "release-verification.json"
FORMAT = "relay.review.v1"


def build_report(cards: list[Card], store: Store) -> dict:
    """Rehearse only reviewed procedures on public fixtures, on a fresh ledger."""
    by_key = {c.key: c for c in cards}
    if (
        set(by_key) != set(LESSONS)
        or len(cards) != len(LESSONS)
        or any(c.digest != by_key[c.key].digest for c in approved_examples())
    ):
        raise ValueError("Review set differs from reference procedures")
    if store.summary()["runs"]:
        raise ValueError("Use a fresh QA database")
    finder = index([by_key[k] for k in LESSONS])
    cases = load_cases()
    for c in cases:
        w = c.begin()
        res = run(w, c.text, finder)
        if not grade(c, w, res)["passed"]:
            raise ValueError("Development replay failed")
        store.record(uuid.uuid4().hex, c.uid, "guarded", res)
    rows = store.recent(500)
    counts = store.summary()
    if counts["runs"] != len(cases) or counts["verified"] != sum(c.writes for c in cases):
        raise ValueError("SQL totals do not match observed repairs")
    checks = []
    for name in LESSONS:
        lesson = memory_lesson(name)
        verified = [r for r in rows if r["verified"] and r["used"] == name]
        if not verified or any(r["revision"] != by_key[name].digest[:12] for r in verified):
            raise ValueError("Missing or inconsistent attribution")
        report = lesson["review"]
        if not report["passed"] or lesson["unsafe"]["passed"]:
            raise ValueError("Expected a clean release and a failing negative control")
        checks.append(
            {
                "procedure": name,
                "revision": by_key[name].digest,
                "checked": len(report["cases"]),
                "regression": sum(x["set"] == "regression" for x in report["cases"]),
                "weakened_failures": sum(not x["passed"] for x in lesson["unsafe"]["cases"]),
                "verified_reuse": len(verified),
            }
        )
    return {
        "schema": FORMAT,
        "dataset": "public_synthetic",
        "retrieval": "local",
        "model": "none",
        "procedures": checks,
        "sql": {
            k: counts[k]
            for k in ("runs", "verified", "reused", "blocked", "escalated", "writes", "steps", "tokens")
        },
    }


def local_report():
    with TemporaryDirectory() as folder:
        return build_report(approved_examples(), Store(Path(folder) / "checks.sqlite3"))


def encoded(report: dict) -> bytes:
    return (
        json.dumps(report, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("ascii")


def checksum(data: bytes):
    return hashlib.sha256(data).hexdigest()


def remote_check(client, report: dict, *, upload=False, receipt: Path = RECEIPT, registry=None):
    """Store one small review report, then require a byte match from a separate agent."""
    registry = load_registry(client) if registry is None else registry
    data = encoded(report)
    if (
        data != encoded(local_report())
        or len(registry) != len(LESSONS)
        or set(registry.values()) != {x["revision"] for x in report["procedures"]}
    ):
        raise MekoError("release_mismatch")
    digest = checksum(data)
    if upload:
        aid = "relay-quality"
        cid = client.conversation(aid, "release-" + uuid.uuid4().hex, "Relay | Review evidence")
        response = client.call(
            "artifact_put",
            agent_id=aid,
            conversation_id=cid,
            filename="relay-review-" + digest[:12] + ".json",
            content_type="application/json",
            content_base64=base64.b64encode(data).decode("ascii"),
        )
        info = response.get("data", response)
        if not isinstance(info, dict) or info.get("content_hash") != digest:
            raise MekoError("artifact_unconfirmed")
    aid = "relay-independent-review"
    other = client.conversation(aid, "verify-" + uuid.uuid4().hex, "Relay | Read review evidence")
    response = client.call("artifact_get", agent_id=aid, conversation_id=other, content_hash=digest)
    info = response.get("data", response)
    try:
        if (
            not isinstance(info, dict)
            or info.get("content_hash", digest) != digest
            or not isinstance(info.get("content_base64"), str)
            or len(info["content_base64"]) > 16_384
            or base64.b64decode(info["content_base64"], validate=True) != data
        ):
            raise MekoError("artifact_mismatch")
    except (ValueError, binascii.Error):
        raise MekoError("artifact_mismatch") from None
    stamp = {"schema": FORMAT, "verified": timestamp(), "digest": digest, "bytes": len(data)}
    receipt.parent.mkdir(parents=True, exist_ok=True)
    tmp = receipt.with_suffix(".tmp")
    tmp.write_text(json.dumps({**stamp, "datapack": client.datapack_id}), encoding="utf-8")
    tmp.replace(receipt)
    return stamp
