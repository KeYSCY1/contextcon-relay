"""Pure projections for Meko messages. No client, account, disk or network access.

The caller supplies an engine run and optionally a scripted resolution. This
checks the recorded evidence, not the underlying workspace (see grader.grade).
Only fixed categories, public version prefixes and action names can leave.
"""

from __future__ import annotations

from .ledger import is_trace_category
from .meko import MekoError
from .world import WRITES, future_slot, supported_cache

# Frozen review.v1 versions. Do not accept arbitrary hex strings as telemetry.
# An optional, datapack-scoped registration must also include the exact digest.
_RELEASE = {
    "pages": "d3a833f70084e71acf5fb13c0e4054beff67c9c410511487500b665086c69399",
    "events": "427ebbbbbdf3d887ee76381a158e9bd8c9c9bbd309c2e690caa454d6dc2aa4d9",
    "digest": "70b5299cd20b3e27bb43ab945db51990840fac039001479716de8547ddda2719",
}
_SUCCESS = {"verified_repair": "exported", "verified_resume": "next_slot"}
_PAIRED_REASONS = {
    **_SUCCESS,
    "already_healthy": "available",
    "delivery_handoff": "already_queued",
    "scope_guidance": "choose_workspace",
    "scheduled_effect": "future",
    "inconclusive": "incomplete",
}
_CONTROLS = {
    "http": 200,
    "unseated_member_http": 403,
    "neighbor_on_request_http": 403,
    "requester_on_neighbor_http": 403,
    "neighbor_own_http": 200,
}
_ACTORS = {
    "intake": ("triage", "search", "consent", "disposition"),
    "diagnostic": ("account", "ledger", "schedule", "evaluate", "choose", "resync", "resume"),
    "customer": ("probe", "verify"),
}
_EXPERT_ACTIONS = (
    "expert_assess",
    "account",
    "consent",
    "ledger",
    "schedule",
    "resync",
    "resume",
    "expert_disposition",
)
_SEARCH = {
    "local": ("hybrid", "bm25"),
    "meko": ("context_search", "knowledgebase_search"),
    "snapshot": ("snapshot", "hybrid", "bm25"),
}


def _require(condition) -> None:
    if not condition:
        raise MekoError("invalid_trace")


def _segments(trace: list) -> tuple[list, list]:
    _require(type(trace) is list and 4 <= len(trace) <= 48)
    split = None
    for i, event in enumerate(trace, 1):
        _require(
            type(event) is dict
            and type(event["step"]) is int
            and event["step"] == i
            and type(event["detail"]) is dict
        )
        op, actor = event["action"], event["actor"]
        _require(type(op) is str and type(actor) is str)
        if split is None:
            _require(op in _ACTORS.get(actor, ()))
            if op == "disposition":
                split = i
        else:
            _require(
                (actor == "script_expert" and op in _EXPERT_ACTIONS)
                or (actor == "customer" and op == "verify")
            )
    _require(split is not None)
    auto, expert = trace[:split], trace[split:]
    plan = [e["action"] for e in auto]
    _require(plan[:3] == ["triage", "search", "account"] and all(plan.count(k) == 1 for k in plan[:3]))
    if expert:
        tail = [e["action"] for e in expert]
        _require(
            auto[-1]["detail"]["status"] == "escalate"
            and tail[:2] == ["expert_assess", "account"]
            and tail[-1] == "expert_disposition"
            and all(tail.count(k) == 1 for k in ("expert_assess", "account", "expert_disposition"))
        )
        # Escalating an uncertain or failed mutation never authorizes another one.
        _require(not (WRITES.intersection(plan) and WRITES.intersection(tail)))
    return auto, expert


def _source(search: dict) -> str:
    backend, method = search.get("backend"), search.get("method")
    _require(
        (backend is None or type(backend) is str and backend in _SEARCH)
        and (method is None or type(method) is str)
    )
    matches = search["matches"]
    _require(type(matches) is list and all(is_trace_category("card", key) for key in matches))
    if method == "skipped" or backend is None:
        _require(not matches and method in (None, "skipped"))
        return "skipped" if method == "skipped" else "none"
    # Paired trials retain the backend, but omit method and raw hits.
    _require(method is None or method in _SEARCH[backend])
    return backend


def _revision(auto: list, used: str | None, approved: dict | None) -> str:
    eligible = [e for e in auto if e["action"] == "evaluate" and e["detail"].get("eligible") is True]
    writes = [e for e in auto if e["action"] in WRITES]
    if used is None:
        _require(not (eligible and writes))
        return "none"
    _require(
        is_trace_category("card", used)
        and used in _RELEASE
        and used in auto[1]["detail"]["matches"]
        and len(eligible) == len(writes) == 1
    )
    digest = _RELEASE[used]
    if approved is not None:
        _require(type(approved) is dict and any(type(v) is str and v == digest for v in approved.values()))
    checked, write = eligible[0], writes[0]
    d = checked["detail"]
    _require(
        d["card"] == used
        and d["revision"] == digest[:12]
        and d["rejected_by"] == []
        and checked["step"] < write["step"]
    )
    read = "schedule" if used == "digest" else "ledger"
    _require(any(e["action"] == read and e["step"] < checked["step"] for e in auto))
    return digest[:12]


def _write_proof(rows: list, intent: str, used: str | None, write: dict) -> dict:
    op = write["action"]
    read = "schedule" if op == "resume" else "ledger"
    prior = {e["action"]: e["detail"] for e in rows if e["step"] < write["step"]}
    account, grant, diagnosis = prior["account"], prior["consent"], prior[read]
    _require(
        sum(e["action"] == "consent" for e in rows) == 1
        and grant["action"] == op
        and grant["granted"] is True
        and grant.get("operator", True) is True
    )
    _require(_authorized(account))
    if op == "resume":
        _require(
            intent == "digest"
            and used in (None, "digest")
            and account["cached_csv"] is True
            and diagnosis["job"] == "five_errors"
            and diagnosis["sent"] is False
            and all(diagnosis[k] is True for k in ("owner", "connection", "fresh", "enabled", "audience_ok"))
            and future_slot(diagnosis["clock_utc"], diagnosis["slot"])
        )
    else:
        _require(
            intent == "export"
            and account["cached_csv"] is False
            and diagnosis["source"] == "complete"
            and diagnosis["active_csv"] is True
            and supported_cache(
                {
                    "connector": account["connector"],
                    "truncated": diagnosis["truncated"],
                    "event_conflict": diagnosis["event_conflict"],
                }
            )
        )
        _require(used in (None, "pages" if account["connector"] == "legacy" else "events"))
    return diagnosis


def _authorized(account: dict) -> bool:
    return account["scope"] == "matched" and all(
        account[k] is True
        for k in ("paid", "payment_confirmed", "subscription_active", "seat", "report_access")
    )


def _http_ok(check: dict) -> bool:
    return all(type(check.get(k)) is int and check[k] == v for k, v in _CONTROLS.items())


def _retest(rows: list, intent: str, outcome: str, reason: str, used: str | None, writes: int | None) -> str:
    """A receipt alone, a read-only probe or an earlier phase cannot certify a fix."""
    mutations = [e for e in rows if e["action"] in WRITES]
    checks = [e for e in rows if e["action"] == "verify"]
    probes = [e for e in rows if e["action"] == "probe"]
    _require(len(mutations) <= 1 and len(checks) <= 1 and len(probes) <= 1)
    if outcome == "already_healthy":
        _require(
            not mutations
            and not checks
            and writes == 0
            and reason == "available"
            and intent == "export"
            and len(probes) == 1
            and probes[0] is rows[-2]
        )
        account = rows[2]["detail"]
        _require(_authorized(account) and account["cached_csv"] is True)
        proof = probes[0]["detail"]
        _require(proof["test"] == "export_probe" and proof["verified"] is True and _http_ok(proof))
        return "export_probe"
    if not mutations:
        _require(
            not checks and outcome not in _SUCCESS and reason != "verification_failed" and writes in (None, 0)
        )
        return "none"
    change = mutations[0]
    receipt = change["detail"]
    _require(receipt.get("duplicate", False) is False)
    if receipt["receipt"] == "blocked":
        _require(
            not checks
            and outcome in ("blocked", "escalate")
            and writes in (None, 0)
            and reason != "verification_failed"
        )
        if used is not None:
            _write_proof(rows, intent, used, change)
        return "none"
    _require(
        receipt["receipt"] == "accepted" and len(checks) == 1 and change is rows[-3] and checks[0] is rows[-2]
    )
    proof = checks[0]["detail"]
    resume = change["action"] == "resume"
    test = "next_sandbox_slot" if resume else "original_export"
    _require(proof["test"] == test)
    diagnosis = _write_proof(rows, intent, used, change)
    if proof["verified"] is False:
        _require(outcome == "escalate" and reason == "verification_failed")
        return "failed"
    expected = "verified_resume" if resume else "verified_repair"
    _require(
        proof["verified"] is True
        and writes in (None, 1)
        and outcome == expected
        and reason == _SUCCESS[expected]
    )
    if resume:
        _require(
            type(proof["queued"]) is int and proof["queued"] == 1 and proof["clock_utc"] == diagnosis["slot"]
        )
    else:
        _require(_http_ok(proof))
    return test


def _summary(result: dict, expert: dict | None, approved: dict | None) -> dict:
    _require(type(result) is dict)
    auto, tail = _segments(result["trace"])
    intent = auto[0]["detail"]["intent"]
    outcome, reason, used = (result[k] for k in ("status", "reason", "used"))
    _require(
        is_trace_category("intent", intent)
        and is_trace_category("status", outcome)
        and is_trace_category("reason", reason)
    )
    if outcome in _PAIRED_REASONS or reason in _PAIRED_REASONS.values():
        _require(_PAIRED_REASONS.get(outcome) == reason)
    _require(all(result[k] == auto[-1]["detail"][k] for k in ("status", "reason", "used")))
    metrics = result["metrics"]
    _require(
        type(metrics) is dict
        and all(
            type(metrics[k]) is int and 0 <= metrics[k] <= 1_000_000 for k in ("calls", "input", "output")
        )
        and type(metrics["writes"]) is int
        and metrics["writes"] in (0, 1)
    )
    source = _source(auto[1]["detail"])
    if "backend" in result:
        _require(
            type(result["backend"]) is str
            and result["backend"] in _SEARCH
            and (source in ("skipped", "none") or source == result["backend"])
        )
    revision = _revision(auto, used, approved)
    retest = _retest(auto, intent, outcome, reason, used, metrics["writes"])
    phase, plan = "auto", auto
    if expert is not None:
        _require(type(expert) is dict and tail and expert.get("used") is None)
        outcome = expert["status"]
        _require(
            type(outcome) is str
            and outcome in (*_SUCCESS, "escalate")
            and outcome == tail[-1]["detail"]["status"]
        )
        failed = any(e["action"] == "verify" and e["detail"].get("verified") is False for e in tail)
        reason = _SUCCESS.get(outcome, "verification_failed" if failed else "unresolved")
        retest = _retest(tail, intent, outcome, reason, None, None)
        phase, plan = "script_expert", tail
        source, revision, used = "none", "none", None

    label = "Automatic support" if phase == "auto" else "Scripted specialist"
    return {
        "input": f"Synthetic report support request ({intent}).",
        "output": f"{label} ended with {outcome} ({reason}). Customer check {retest}.",
        "metadata": {
            "outcome": outcome,
            "procedure": used or "none",
            "sandbox": True,
            "phase": phase,
            "source": source,
            "revision": revision,
            "retest": retest,
            "reason": reason,
        },
        "plan": [e["action"] for e in plan],
    }


def build_message(result: dict, *, expert: dict | None = None, approved: dict | None = None) -> dict:
    """Return only the four public content fields of conversation_add_message.

    Pass engine.run's result for the automatic phase. For a scripted follow-up,
    supply the same result with the combined trace, and expert=_expert(...).
    Pass CloudSession.registry as approved to additionally pin cloud revisions.
    The caller owns conversation IDs, phase-specific seeds and token accounting.
    """
    try:
        return _summary(result, expert, approved)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError):
        raise MekoError("invalid_trace") from None


def message_receipt(record: dict) -> dict:
    """Project an unwrapped tool reply. A saved turn does not confirm indexing."""
    if type(record) is not dict:
        record = {}
    mid = record.get("message_id")

    def flag(name):
        value = record.get(name)
        return "skipped" if type(value) is str and value == "quota_exceeded" else "unknown"

    return {
        "saved": (
            type(mid) is str
            and bool(mid.strip())
            and not record.get("error")
            and not record.get("detail")
            and record.get("status") not in ("error", "failed")
        ),
        "indexing": flag("conversation_search_skipped"),
        "extraction": flag("memory_extraction_skipped"),
    }
