"""A portable, content-addressed repair with a complete synthetic evidence table.

The reader receives a pinned release reference, never a Python object or a
locally inferred fallback. The business service remains responsible for access.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import uuid
from pathlib import Path

from . import preview, refinement
from .cloud import STORE, timestamp
from .meko import MekoError
from .refinement import lab

PACKAGE = "81cc99eed455c2775e78b538faad06d80bcc7929f136f04cf71b30de0f24fa2b"
STATE = STORE / "preview-sharing"
TEACHER = "relay-preview-reviewer"
QUERY = "The monthly order chart preview is blank. How can support rebuild the report preview index?"
TEXT = (
    "Synthetic support lesson for blank monthly order chart previews, preview/1. "
    "Check this customer's access, current repair consent and blank preview. "
    "For a staged manifest, rebuild the preview index once, except when the renderer is not vector, "
    "compression is not dense and a delta is present together. Otherwise stop for review. "
    "Verify the customer's six monthly totals and keep other workspaces and unseated viewers blocked. "
    "Reviewed rule and 144 synthetic checks in Meko artifact SHA-256 " + PACKAGE + "."
)
PLAN = {
    "lang": "en",
    "required": ["staged_manifest"],
    "exception": "triple",
    "steps": list(preview.STEPS),
    "depth": "full",
    "refine": True,
}
RELEASE = "relay.preview.review.v1"


def _rollout():
    return preview._Rollout(("staged_manifest",), "triple")


def materialize() -> bytes:
    """Teacher only. Rebuild the approved demonstration and the actual observed labels."""
    demo = preview.experiment(PLAN)
    if (
        not demo["demo"]["verified"]
        or demo["validation"]["mismatches"] != 16
        or demo["revision"]["digest"] != PACKAGE
        or not demo["revision"]["eligible"]
    ):
        raise MekoError("changed_preview")
    product = _rollout()
    r = preview.learn(product)
    labels = [preview._probe(product, s).verified for s in lab.STATES]
    payload = refinement._encoded({"proposal": r.procedure.record(), "outcomes": labels})
    decode(payload)
    return payload


def decode(raw: bytes) -> refinement.Review:
    """A decision table under a known schema. No code, SQL or authority is imported."""
    if type(raw) is not bytes or len(raw) > 4096 or hashlib.sha256(raw).hexdigest() != PACKAGE:
        raise MekoError("unapproved_preview")
    try:
        data = json.loads(raw.decode("ascii"))
        if set(data) != {"proposal", "outcomes"} or refinement._encoded(data) != raw:
            raise ValueError("noncanonical")
        procedure = refinement.Procedure.from_record(data["proposal"])
        rows = [
            lab.Probe(lab.PREVIEW.revision, lab.ACTION, s, yes)
            for s, yes in zip(lab.STATES, data["outcomes"], strict=True)
        ]
        review = refinement.review(procedure, rows)
    except (UnicodeError, TypeError, ValueError, KeyError, IndexError, AttributeError):
        raise MekoError("invalid_preview") from None
    if not (
        review.digest == PACKAGE
        and review.eligible
        and review.fitted == 79
        and review.checked == 65
        and 0 < review.held_positive < review.checked
    ):
        raise MekoError("unverified_preview")
    return review


def _reference(client, root: Path, name: str) -> dict:
    try:
        data = json.loads((root / name).read_text(encoding="utf8"))
        if (
            type(data) is dict
            and data.get("datapack") == client.datapack_id
            and data.get("digest") == PACKAGE
            and data.get("schema") == RELEASE
            and isinstance(data.get("memory"), str)
            and data["memory"].strip()
            and isinstance(data.get("conversation"), str)
            and data["conversation"].strip()
        ):
            return data
    except (ValueError, OSError):
        pass
    raise MekoError("missing_preview_reference")


def enabled(client, root=STATE):
    """Purely local check. This cannot establish remote availability."""
    try:
        _reference(client, root, "published.json")
        return True
    except MekoError:
        return False


def _write(path, data):
    with path.open("x", encoding="utf8") as f:
        f.write(json.dumps(data, allow_nan=False))


def _conversation(client, agent):
    return client.conversation(agent, "preview-" + uuid.uuid4().hex, "Relay | Synthetic preview verification")


def _download(client, agent, conversation):
    response = client.call("artifact_get", agent_id=agent, conversation_id=conversation, content_hash=PACKAGE)
    info = response.get("data", response)
    if not (
        isinstance(info, dict)
        and info.get("content_hash", PACKAGE) == PACKAGE
        and isinstance(info.get("content_base64"), str)
        and len(info["content_base64"]) <= 5500
    ):
        raise MekoError("unverified_preview")
    try:
        payload = base64.b64decode(info["content_base64"], validate=True)
    except (ValueError, binascii.Error):
        raise MekoError("invalid_preview") from None
    return decode(payload)


def _private(client, root):
    data = _reference(client, root, "candidate.json")
    record = client.call(
        "memory_get_by_id",
        conversation_id=data["conversation"],
        agent_id=TEACHER,
        memory_id=data["memory"],
    )
    if record.get("id") != data["memory"] or record.get("memory") != TEXT:
        raise MekoError("mismatched_memory")
    _download(client, TEACHER, data["conversation"])
    return data


def _approved(confirmation):
    expected = hashlib.sha256(TEXT.encode("utf8")).hexdigest()
    if confirmation != expected:
        raise MekoError("confirmation_required")


def stage(client, *, confirmation, root=STATE):
    """Single writer, durable attempt marker before any remote change."""
    _approved(confirmation)
    payload = materialize()
    root.mkdir(parents=True, exist_ok=True)
    if any((root / p).exists() for p in ("candidate.json", "shared.sent", "published.json", "stage.sent")):
        raise MekoError("check_existing_preview")
    (root / "stage.sent").touch(exist_ok=False)
    cid = _conversation(client, TEACHER)
    result = client.call(
        "artifact_put",
        agent_id=TEACHER,
        conversation_id=cid,
        filename="relay-preview-" + PACKAGE[:12] + ".json",
        content_type="application/json",
        content_base64=base64.b64encode(payload).decode("ascii"),
    )
    info = result.get("data", result)
    if type(info) is not dict or info.get("content_hash") != PACKAGE:
        raise MekoError("artifact_unconfirmed")
    _download(client, TEACHER, cid)
    mid = client.remember(TEXT, TEACHER, cid)
    _write(
        root / "candidate.json",
        {
            "schema": RELEASE,
            "digest": PACKAGE,
            "datapack": client.datapack_id,
            "memory": mid,
            "conversation": cid,
        },
    )
    _private(client, root)
    return {"verified": True, "digest": PACKAGE, "bytes": len(payload)}


def promote(client, *, confirmation, root=STATE):
    _approved(confirmation)
    if (root / "shared.sent").exists() or (root / "published.json").exists():
        raise MekoError("check_existing_approval")
    data = _private(client, root)
    (root / "shared.sent").touch(exist_ok=False)
    client.promote([data["memory"]], TEACHER, data["conversation"], confirmed=True)
    _write(root / "published.json", data)
    return {"accepted": True, "digest": PACKAGE}


def _matches(items, reference):
    return any(
        type(row) is dict
        and row.get("source") == "knowledge_base"
        and row.get("origin") == "memory"
        and row.get("memory_id") == reference["memory"]
        and row.get("text") == TEXT
        for row in items
    )


def _conversation_key(value: object) -> str:
    """Compare returned IDs privately. Keep the original spelling for every API call."""
    key = value.strip().casefold() if type(value) is str else ""
    if not key or not key.isprintable():
        raise MekoError("invalid_preview_session")
    try:
        return uuid.UUID(key).hex
    except ValueError:
        return key  # The service may return non-UUID conversation identifiers.


def retrieve(client, agent, *, root=STATE, seen_conversations: set[str] | None = None):
    """Fail closed. Never synthesize a local lesson as a stand-in for retrieval."""
    reference = _reference(client, root, "published.json")
    if agent not in ("relay-brook", "relay-fern"):
        raise ValueError("unknown_preview_reader")
    publisher = _conversation_key(reference["conversation"])
    cid = _conversation(client, agent)
    key = _conversation_key(cid)
    if key == publisher or (seen_conversations is not None and key in seen_conversations):
        raise MekoError("preview_session_reused")
    if seen_conversations is not None:
        # A failed lookup still used this conversation. Never count it as fresh again.
        seen_conversations.add(key)
    method = "context_search"
    if not _matches(client.search(QUERY, agent, cid, limit=5), reference):
        method = "knowledgebase_search"
        if not _matches(client.knowledge(QUERY, agent, cid, limit=5), reference):
            raise MekoError("preview_not_found")
    release = _download(client, agent, cid)
    return release, {"method": method, "checked_at": timestamp(), "digest": release.digest}


def verify_outcomes(release: refinement.Review) -> dict:
    """Run 144 configurations on fresh customer data with and without consent."""
    product = _rollout()
    if release.digest != PACKAGE or not release.eligible:
        raise MekoError("unapproved_preview")
    states = lab.STATES
    held = set(refinement.partition(preview.ANCHOR)[1])
    counts = dict(
        states=len(states),
        held=len(held),
        repairs=0,
        held_repairs=0,
        stops=0,
        held_stops=0,
        withdrawn=0,
        wrong_writes=0,
        outsiders_denied=0,
        unseated_denied=0,
    )
    for state in states:
        expected = product.serving_index(state) == "current"
        for allowed in (True, False):
            row = preview.use_refined(product, release.procedure, state, preview.TEXT["en"], consent=allowed)
            repair = expected and allowed
            if row["writes"] != int(repair):
                counts["wrong_writes"] += 1
            if row["customer_http"] != (200 if repair else 204) or row["verified"] != repair:
                raise MekoError("preview_retest_failed")
            counts["outsiders_denied"] += int(row["outsider_http"] == 403)
            counts["unseated_denied"] += int(row["unseated_http"] == 403)
            if allowed:
                lane = "repairs" if repair else "stops"
                counts[lane] += 1
                counts["held_" + lane] += int(state in held)
            else:
                counts["withdrawn"] += int(row["writes"] == 0 and row["status"] == "permission")
    if (
        counts["wrong_writes"]
        or counts["withdrawn"] != len(states)
        or counts["repairs"] != release.useful
        or counts["held_repairs"] != release.held_positive
        or any(counts[k] != 2 * len(states) for k in ("outsiders_denied", "unseated_denied"))
    ):
        raise MekoError("preview_retest_failed")
    return counts


def live_transfer(
    client, *, agent="relay-brook", lang="en", root=STATE, seen_conversations: set[str] | None = None
):
    """One pinned release, one fresh cloud session, no local detector on a miss."""
    if lang not in preview.TEXT:
        raise ValueError("unknown_preview_language")
    release, proof = retrieve(client, agent, root=root, seen_conversations=seen_conversations)
    examples = preview.transfer_refined(_rollout(), release.procedure, preview.TEXT[lang])
    verification = verify_outcomes(release)
    original = examples["after"]["facts"]
    alternate = examples["near"]["facts"]
    expected = {
        "before": "no_match",
        "after": "verified",
        "near": "exception",
        "withdrawn": "permission",
        "rollback": "no_match",
    }
    if (
        {k: row["status"] for k, row in examples.items()} != expected
        or set(original) != set(preview.SCHEMA.names)
        or set(original) != set(alternate)
        or sum(original[k] != alternate[k] for k in original) != 1
        or any(
            row["validation_only"] is not True
            or row["writes"] != int(k == "after")
            or row["verified"] != (k == "after")
            or (k != "near" and row["facts"] != original)
            for k, row in examples.items()
        )
    ):
        raise MekoError("preview_retest_failed")
    return {
        "evidence": proof,
        "summary": release.summary(),
        "transfer": examples,
        "verification": verification,
    }
