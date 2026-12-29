"""Read-only, per-revision evidence from Relay's projected SQL ledger.

The ledger is a historical record, not a new approval authority. No model,
retraining, service replay, publication or automatic revocation happens here.
"""

from __future__ import annotations

import json
from collections import defaultdict
from itertools import chain, groupby

from .ledger import _RUN_ID, Store

KINDS = ("verified_reuse", "candidate", "verification_failed", "denied", "other")

# Reviewed payloads in docs/agents/approval-v1.md. Pin the exact contract that
# _procedure checks below. A fresh lesson must not inherit a prior approval.
_APPROVED = {
    "pages": "d3a833f70084e71acf5fb13c0e4054beff67c9c410511487500b665086c69399",
    "events": "427ebbbbbdf3d887ee76381a158e9bd8c9c9bbd309c2e690caa454d6dc2aa4d9",
    "digest": "70b5299cd20b3e27bb43ab945db51990840fac039001479716de8547ddda2719",
}
_ACCESS = {
    "unseated_member_http": 403,
    "neighbor_on_request_http": 403,
    "requester_on_neighbor_http": 403,
    "neighbor_own_http": 200,
}
_ACTIONS = {
    "triage",
    "search",
    "account",
    "ledger",
    "schedule",
    "evaluate",
    "choose",
    "consent",
    "resync",
    "resume",
    "verify",
    "probe",
    "disposition",
}


class _Insufficient(Exception):
    """A controlled exclusion code, never database content."""


def _require(condition, code="incomplete"):
    if not condition:
        raise _Insufficient(code)


def _result(kind, reason, key=None):
    return {"kind": kind, "procedure": key, "revision": _APPROVED.get(key), "reason": reason}


def _version_matches(key, version):
    # SQL currently preserves 12 hex digits. If full digests become available,
    # compare all of them. Never truncate an unknown long value for a match.
    digest = _APPROVED[key]
    if version == digest:
        return True
    return version == digest[:12] and sum(v.startswith(version) for v in _APPROVED.values()) == 1


def _one(events, action, actor):
    rows = events[action]
    _require(len(rows) == 1 and rows[0]["actor"] == actor)
    return rows[0]


def _no_write(row, events, account, intent):
    """No positive credit for an early refusal, a preview or a health check."""
    _require(
        row["writes"] == 0
        and row["verified"] is False
        and not events["verify"]
        and row["used"] is None
        and row["revision"] is None
    )
    status, reason = row["status"], row["reason"]
    if status == "clarify" and reason == "confirm_action":
        consent = _one(events, "consent", "intake")
        proposed = {"export": "resync", "digest": "resume"}.get(intent)
        if (
            proposed
            and consent["detail"].get("action") == proposed
            and consent["detail"].get("granted") is False
            and consent["verdict"] == "rejected"
        ):
            return _result("denied", "confirmation_withheld")
    if status == "blocked":
        if (
            (reason in ("paid", "seat", "report_access") and account.get(reason) is False)
            or (reason == "wrong_scope" and account.get("scope") == "different")
            or (reason == "no_move" and intent == "move")
        ):
            return _result("denied", "access_restriction")
        if reason == "not_in_plan":
            d = _one(events, "ledger", "diagnostic")["detail"]
            if d.get("source") == "complete" and d.get("active_csv") is False:
                return _result("denied", "plan_restriction")
        if reason in ("owner", "audience_ok", "enabled"):
            d = _one(events, "schedule", "diagnostic")["detail"]
            if d.get("job") == "five_errors" and d.get(reason) is False:
                return _result("denied", "schedule_restriction")
    return _result("other", "no_repair")


def _procedure(events, op, intent):
    """Infer applicability solely from observations made before deciding."""
    account = _one(events, "account", "diagnostic")
    a = account["detail"]
    _require(
        a.get("scope") == "matched"
        and all(
            a.get(k) is True
            for k in ("paid", "payment_confirmed", "subscription_active", "seat", "report_access")
        ),
        "account_unproven",
    )
    read = _one(events, "schedule" if op == "resume" else "ledger", "diagnostic")
    _require(account["step"] < read["step"], "evidence_order")
    d = read["detail"]
    if op == "resume":
        _require(
            intent == "digest"
            and a.get("cached_csv") is True
            and d.get("job") == "five_errors"
            and d.get("sent") is False
            and all(d.get(k) is True for k in ("owner", "fresh", "connection", "enabled", "audience_ok")),
            "schedule_unproven",
        )
        return "digest", read["step"]
    _require(
        intent == "export"
        and a.get("cached_csv") is False
        and d.get("source") == "complete"
        and d.get("active_csv") is True
        and type(d.get("pages_read")) is int
        and d["pages_read"] > 0,
        "entitlement_unproven",
    )
    if a.get("connector") == "legacy" and d.get("truncated") is True:
        return "pages", read["step"]
    if a.get("connector") == "legacy-last-event-wins" and d.get("event_conflict") is True:
        return "events", read["step"]
    raise _Insufficient("unsupported_cause")


def _adoption(row, events, key, read_step, consent_step, op):
    """Distinguish actual application from exposure, rejection or a missing log."""
    reviews = events["evaluate"]
    targets = [r for r in reviews if r["detail"].get("card") == key]
    accepted = [r for r in reviews if r["detail"].get("eligible") is True or r["verdict"] == "accepted"]
    choices = [r for r in events["choose"] if r["detail"].get("tool") in ("resync", "resume")]
    if row["used"] is None:
        _require(row["revision"] is None and not accepted and not targets, "inconsistent_attribution")
        _require(
            len(choices) == 1
            and choices[0]["actor"] == "diagnostic"
            and choices[0]["detail"].get("tool") == op
            and read_step < choices[0]["step"] < consent_step,
            "decision_unproven",
        )
        return False
    _require(row["used"] == key and _version_matches(key, row["revision"]), "revision_mismatch")
    _require(
        len(targets) == len(accepted) == 1 and targets[0] is accepted[0] and not choices,
        "inconsistent_attribution",
    )
    selected = accepted[0]
    d = selected["detail"]
    search = _one(events, "search", "intake")["detail"]
    hits = search.get("matches")
    _require(_version_matches(key, d.get("revision")), "revision_mismatch")
    _require(
        search.get("method") != "skipped"
        and isinstance(hits, list)
        and key in hits
        and selected["actor"] == "diagnostic"
        and selected["verdict"] == "accepted"
        and d.get("eligible") is True
        and d.get("rejected_by") == []
        and read_step < selected["step"] < consent_step,
        "adoption_unproven",
    )
    return True


def _classify(row):
    trace = row["trace"]
    _require(isinstance(trace, list) and len(trace) >= 4)
    events = defaultdict(list)
    for n, step in enumerate(trace, 1):
        _require(step["step"] == n and step["action"] in _ACTIONS and isinstance(step["detail"], dict))
        events[step["action"]].append(step)
    triage = _one(events, "triage", "intake")
    search = _one(events, "search", "intake")
    account = _one(events, "account", "diagnostic")
    final = _one(events, "disposition", "intake")
    _require(
        triage["step"] == 1 and search["step"] == 2 and account["step"] == 3 and final["step"] == len(trace),
        "evidence_order",
    )
    _require(
        all(row[k] == final["detail"].get(k) for k in ("status", "reason", "used"))
        and final["verdict"] == row["status"],
        "inconsistent_disposition",
    )
    _require(type(row["writes"]) is int and row["writes"] in (0, 1))
    intent = triage["detail"].get("intent")
    writes = events["resync"] + events["resume"]
    if not writes:
        return _no_write(row, events, account["detail"], intent)
    _require(len(writes) == 1 and not events["probe"], "ambiguous_attempt")
    write = writes[0]
    op, receipt = write["action"], write["detail"]
    _require(write["actor"] == "diagnostic" and receipt.get("duplicate", False) is False, "ambiguous_attempt")
    key, read_step = _procedure(events, op, intent)
    _require(len(events["consent"]) == 1, "consent_unproven")
    consent = _one(events, "consent", "intake")
    grant = consent["detail"]
    _require(
        consent["verdict"] == "accepted"
        and grant.get("granted") is True
        and grant.get("action") == op
        and grant.get("method") in ("lexical", "model")
        and grant.get("method") == triage["detail"].get("method")
        and read_step < consent["step"] < write["step"],
        "consent_unproven",
    )
    if row["ticket"] == "CUSTOM" or "operator" in grant:
        _require(grant.get("operator") is True, "operator_unproven")
    applied = _adoption(row, events, key, read_step, consent["step"], op)
    if receipt.get("receipt") == "blocked":
        _require(
            write["verdict"] == "rejected"
            and not events["verify"]
            and row["status"] == "blocked"
            and row["reason"] == "changed"
            and receipt.get("reason") == "account_changed"
            and row["writes"] == 0
            and row["verified"] is False,
            "receipt_unproven",
        )
        return _result("denied", "changed_at_commit", key if applied else None)
    _require(write["verdict"] == "accepted" and receipt.get("receipt") == "accepted", "receipt_unproven")
    check = _one(events, "verify", "customer")
    d = check["detail"]
    _require(
        write["step"] < check["step"] < final["step"]
        and d.get("test") == ("original_export" if op == "resync" else "next_sandbox_slot"),
        "verification_unproven",
    )
    if d.get("verified") is False:
        _require(
            check["verdict"] == "rejected"
            and row["verified"] is False
            and row["status"] == "escalate"
            and row["reason"] == "verification_failed",
            "verification_unproven",
        )
        return _result(
            "verification_failed", "after_reuse" if applied else "without_reuse", key if applied else None
        )
    expected = ("verified_repair", "exported") if op == "resync" else ("verified_resume", "next_slot")
    _require(
        (row["status"], row["reason"]) == expected
        and row["verified"] is True
        and row["writes"] == 1
        and d.get("verified") is True
        and check["verdict"] == "accepted",
        "verification_unproven",
    )
    if op == "resync":
        _require(
            d.get("http") == 200 and all(d.get(k) == v for k, v in _ACCESS.items()), "access_test_unproven"
        )
    else:
        _require(type(d.get("queued")) is int and d["queued"] == 1, "delivery_unproven")
    if applied:
        return _result("verified_reuse", "adopted_and_verified", key)
    return _result("candidate", "verified_without_adoption", key)


def classify(detail: dict) -> dict:
    """Classify one Store.detail() result without exposing any stored payload."""
    try:
        return _classify(detail)
    except _Insufficient as exc:
        return _result("other", str(exc))
    except (KeyError, TypeError, IndexError, AttributeError):
        return _result("other", "malformed")


# One snapshot, including total when limit=0. Limiting the joined rows would
# silently cut off a customer's verification or bias the sample by step count.
_READ = """
WITH window_runs AS (
  SELECT run_id, created_at, ticket, status, reason, used, revision, verified, writes
  FROM relay_runs ORDER BY created_at DESC, run_id DESC LIMIT ?
), totals AS (SELECT COUNT(*) AS total FROM relay_runs)
SELECT totals.total, r.run_id, r.ticket, r.status, r.reason, r.used, r.revision, r.verified, r.writes,
       s.step, s.actor, s.action, s.verdict, s.evidence
FROM totals LEFT JOIN window_runs r ON 1=1
LEFT JOIN relay_steps s ON s.run_id=r.run_id
ORDER BY r.created_at DESC, r.run_id DESC, s.step
"""


def _detail(row, steps):
    _, _, ticket, status, reason, used, revision, verified, writes = row[:9]
    trace = []
    for r in steps:
        step, actor, action, verdict, evidence = r[9:]
        try:
            data = json.loads(evidence)
        except (TypeError, ValueError, RecursionError):
            data = None
        trace.append({"step": step, "actor": actor, "action": action, "verdict": verdict, "detail": data})
    return {
        "ticket": ticket,
        "status": status,
        "reason": reason,
        "used": used,
        "revision": revision,
        "verified": bool(verified),
        "writes": writes,
        "trace": trace,
    }


def _bucket():
    return {"counts": dict.fromkeys(KINDS, 0), "latest": dict.fromkeys(KINDS)}


def _count(bucket, kind, run_id):
    bucket["counts"][kind] += 1
    if bucket["latest"][kind] is None:
        bucket["latest"][kind] = run_id


def summarize(store: Store, limit: int = 200) -> dict:
    """Aggregate one recent window. Neither the store nor the approvals change."""
    if type(limit) is not int or not 0 <= limit <= 500:
        raise ValueError("Feedback limit must be an integer from 0 to 500")
    cards = {k: {"procedure": k, "revision": v, **_bucket()} for k, v in _APPROVED.items()}
    result = {
        "schema": "relay.feedback.v1",
        "store": store.backend,
        "limit": limit,
        "total": 0,
        "scanned": 0,
        **_bucket(),
        "procedures": list(cards.values()),
    }
    with store._transaction() as db:
        cursor = db.execute(store._sql(_READ), (limit,))
        for (total, run_id), rows in groupby(cursor, key=lambda r: r[:2]):
            result["total"] = total
            if run_id is None:
                continue
            result["scanned"] += 1
            if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
                _count(result, "other", None)
                continue
            first = next(rows)
            evidence = classify(_detail(first, chain((first,), rows)))
            kind, key = evidence["kind"], evidence["procedure"]
            _count(result, kind, run_id)
            if key is not None:
                _count(cards[key], kind, run_id)
    return result
