"""Opt-in verification of an existing, reviewed procedure across Meko sessions.

No publishing, arbitrary ticket text or locally generated procedure can enter
this path. The second agent only receives knowledge fetched from Meko. The
procedure digest from the earlier exercise is used for post-run attribution
and for a separate replay in which that exact procedure is removed.
"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from .cloud import CloudSession, load_registry, timestamp
from .engine import Matches
from .grader import grade
from .intake import run
from .meko import MekoError
from .model import Model
from .release import remote_check
from .workshop import release_record


def _run(case, reader, *, use_model):
    environment = case.begin()
    result = run(environment, case.text, reader, model=Model() if use_model else None)
    check = grade(case, environment, result)
    metrics = result["metrics"]
    query = next(row for row in environment.log if row["action"] == "search")
    action = next(
        (
            row["detail"]
            for row in environment.log
            if row["action"] == "evaluate" and row["detail"]["eligible"]
        ),
        {},
    )
    item = {
        "status": result["status"],
        "reason": result["reason"],
        "used": result["used"],
        "revision": action.get("revision") if result["used"] else None,
        "writes": metrics["writes"],
        "wrong_attempts": check["wrong_attempts"],
        "passed": check["passed"],
        "position": result["facts"].get("position"),
        "matches": query["detail"]["matches"],
        "trace": environment.log,
        "lookup_ms": query["ms"],
        "metrics": metrics,
    }
    return item, result


def _cloud_run(client, case, agent, registry, use_model, *, broad=True):
    session = CloudSession(client, agent=agent, broad=broad, registry=registry)
    observed = []

    def reader(text):
        original = session(text)
        observed.extend(original.cards)
        evidence = original.evidence
        # No conversation identifier, prompt, provider body or free-text metadata.
        method = evidence.get("method")
        if method not in {"knowledgebase_search", "context_search", "skipped"}:
            raise MekoError("invalid_source")
        safe = {"backend": "meko", "method": method}
        for k in ("context_matches", "context_discarded", "discarded", "hits"):
            if type(evidence.get(k)) is int and 0 <= evidence[k] <= 50:
                safe[k] = evidence[k]
        return Matches(original.cards, safe)

    item, result = _run(case, reader, use_model=use_model)
    audit = {"saved": False, "readback": False}
    try:
        report = session.log(result)
        audit.update(report)
    except MekoError as exc:
        audit["error"] = exc.code
    item["logging"] = audit

    def verify_read():
        if not session.cid or audit["readback"]:
            return
        # A lost reply can still mean a committed message. Re-read only the
        # exact originating session. Never infer success from another session.
        audit["reads"] = audit.get("reads", 0) + 1
        try:
            audit["readback"] = session.readback(result)
        except MekoError as exc:
            audit["read_error"] = exc.code

    return item, observed, verify_read


def perform_transfer(client, repeat, negative, lang, digest, *, use_model=False, broad=True, pending=None):
    record = release_record()
    registry = load_registry(client)
    if (
        not record.get("verified")
        or digest not in registry.values()
        or repeat.text != negative.text
        or lang not in ("en", "zh")
    ):
        raise MekoError("release_mismatch")
    # The existing evidence must be obtained again in this handoff.
    start = perf_counter()
    with TemporaryDirectory() as folder:
        proof = remote_check(client, record["report"], receipt=Path(folder) / "proof.json", registry=registry)
    evidence_ms = round((perf_counter() - start) * 1000, 2)
    enabled, seen, confirm_first = _cloud_run(
        client, repeat, "relay-willow", registry, use_model, broad=broad
    )
    kept = [c for c in seen if c.digest != digest]

    def replay(_):
        return Matches(kept, {"backend": "local", "method": "filtered_replay"})

    omitted, _ = _run(repeat, replay, use_model=use_model)
    lookalike, others, confirm_other = _cloud_run(
        client, negative, "relay-cedar", registry, use_model, broad=broad
    )
    # A successful save can precede its visibility in conversation_get.
    # Retry the read once for an unconfirmed match, never repeat a write.
    confirm_first()
    confirm_other()
    if any(
        row["logging"].get("reads") == 1 and not row["logging"]["readback"] for row in (enabled, lookalike)
    ):
        sleep(4)
        confirm_first()
        confirm_other()
    if pending is not None:
        # Only the batch verifier retains closures. They never enter a response.
        for item, read in ((enabled, confirm_first), (lookalike, confirm_other)):
            if item["logging"].get("reads") and not item["logging"]["readback"]:
                pending.append((item["logging"], read))
    selected = any(c.key == enabled["used"] and c.digest == digest for c in seen)
    return {
        "question": repeat.text,
        "lang": lang,
        "enabled": enabled,
        "omitted": omitted,
        "lookalike": lookalike,
        "proof": {
            "artifact": proof["digest"],
            "verified": proof["verified"],
            "bytes": proof["bytes"],
            "evidence_ms": evidence_ms,
            "revision": digest,
            "model": use_model,
            "fetched": any(c.digest == digest for c in seen),
            "selected": selected,
            "control_fetched": any(c.digest == digest for c in others),
            "recovered": bool(selected and enabled["passed"] and enabled["writes"] == 1),
            "protected": bool(
                lookalike["passed"] and not lookalike["wrong_attempts"] and not lookalike["writes"]
            ),
            "completed": timestamp(),
        },
    }
