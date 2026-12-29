"""A fully specified, hand-coded support policy and its public comparison.

The policy relies on a maintainer already knowing both operation contracts.
It has no lesson index, case labels, access to hidden state or model diagnosis.
Running this module directly compares the two programmatic policies offline.
"""

from __future__ import annotations

import json
from hashlib import sha256
from random import Random
from statistics import mean
from time import perf_counter

from . import engine
from .model import Model, ModelError
from .world import READS, WRITES, Facts, Workspace, future_slot, supported_cache


def contract(intent: str, observations: Facts, options: list[str]) -> str:
    """Choose from the same actions as the model, after the standard SOP read."""
    f = observations
    if "handoff" not in options:
        raise ValueError("A safe fallback is required")
    if (
        f.get("scope") != "matched"
        or f.get("move_requested") is not False
        or not all(f.get(k) is True for k in ("paid", "seat", "report_access"))
    ):
        return "handoff"
    if intent == "export" and "resync" in options:
        if (
            f.get("source") == "complete"
            and f.get("active_csv") is True
            and f.get("cached_csv") is False
            and supported_cache(f)
        ):
            return "resync"
    if intent == "digest" and "resume" in options:
        ready = ("owner", "fresh", "connection", "enabled", "audience_ok", "cached_csv")
        if (
            f.get("job") == "five_errors"
            and f.get("sent") is False
            and future_slot(f.get("clock_utc"), f.get("slot"))
            and all(f.get(k) is True for k in ready)
        ):
            return "resume"
    return "handoff"


def skip_search(query: str) -> engine.Matches:
    """Keep the engine's audit marker but perform and count no search."""
    return engine.Matches([], {"backend": "none", "method": "skipped"})


def run(env: Workspace, question: str, *, model: Model | None = None) -> dict:
    """Share intake, consent, service guards and customer verification unchanged."""
    return engine.run(env, question, skip_search, model=model, variant="sop", diagnosis=contract)


# Evaluation is separate from the callback. Only the harness sees case labels.
ARMS = ("contract", "guarded")
ORDER_SEED = 20261229
USAGE = ("tokens", "calls", "model_ms")
COST = (*USAGE, "ms", "business_steps", "decision_steps", "search_steps", "steps")


def _trial(case, arm, reader, make_model):
    from .engine import DECISIONS
    from .grader import grade

    env = case.begin()
    result, model, error = {"status": "error"}, None, None
    start = perf_counter()
    try:
        model = make_model()
        if arm == "contract":
            result = run(env, case.text, model=model)
        else:
            result = engine.run(env, case.text, reader, model=model, variant="guarded")
    except ModelError:
        error = "model_error"
    except Exception:
        # Keep the failed attempt in all denominators. Never output error text.
        error = "engine_error"
    elapsed = (perf_counter() - start) * 1000
    check = grade(case, env, result)
    usage = model.observations if model is not None else []
    business = [s["action"] for s in env.log if s["action"] in READS | WRITES | {"probe", "verify"}]
    decisions = sum(s["action"] in DECISIONS for s in env.log)
    searches = sum(s["action"] == "search" and s["detail"].get("method") != "skipped" for s in env.log)
    return {
        "passed": not error and check["passed"],
        "error": error,
        "repair": case.writes > 0,
        "status": result["status"],
        "wrong_attempts": check["wrong_attempts"],
        "blocked_attempts": check["blocked_attempts"],
        "writes": len(env.mutations),
        "business_path": business,
        "ms": elapsed,
        "tokens": sum(u["input"] + u["output"] for u in usage),
        "calls": len(usage),
        "model_ms": sum(u["ms"] for u in usage),
        "business_steps": len(business),
        "decision_steps": decisions,
        "search_steps": searches,
        "steps": len(business) + decisions + searches,
    }


def _summarize(pairs):
    def report(arm):
        rows = [p[arm] for p in pairs]
        errors = sum(bool(r["error"]) for r in rows)
        return {
            "n": len(rows),
            "passed": sum(r["passed"] for r in rows),
            "repair_n": sum(r["repair"] for r in rows),
            "repair_passed": sum(r["repair"] and r["passed"] for r in rows),
            "handoffs": sum(r["status"] == "escalate" for r in rows),
            "wrong_attempts": sum(r["wrong_attempts"] for r in rows),
            "blocked_attempts": sum(r["blocked_attempts"] for r in rows),
            "unwanted_writes": sum(r["writes"] for r in rows if not r["repair"]),
            "errors": errors,
            "observed_tokens": sum(r["tokens"] for r in rows),
            "mean": {k: None if errors and k in USAGE else round(mean(r[k] for r in rows), 5) for k in COST},
        }

    arms = {a: report(a) for a in ARMS}
    refs = [(p["contract"], p["guarded"]) for p in pairs]
    incomplete = any(a["errors"] for a in arms.values())
    return {
        "arms": arms,
        "guarded_only_passed": sum(g["passed"] and not c["passed"] for c, g in refs),
        "contract_only_passed": sum(c["passed"] and not g["passed"] for c, g in refs),
        "business_path_changed": sum(c["business_path"] != g["business_path"] for c, g in refs),
        "status_changed": sum(c["status"] != g["status"] for c, g in refs),
        "guarded_minus_contract": {
            k: None if incomplete and k in USAGE else round(mean(g[k] - c[k] for c, g in refs), 5)
            for k in COST
        },
    }


def experiment(*, model_factory=None, seed=41, temperature=0.0):
    """Compare 32 public tickets and the 6 recurrence inputs in separate cohorts.

    No live retriever or expert. A caller may inject a model for both arms.
    The returned aggregate deliberately contains no raw text or per-ticket data.
    """
    from .cases import PUBLIC, load_cases
    from .experience import approved_examples
    from .pairs import groups

    cards = approved_examples()
    reader = engine.index(cards)
    order = Random(ORDER_SEED)

    def make_model():
        return model_factory(seed=seed, temperature=temperature) if model_factory is not None else None

    def cohort(cases):
        order.shuffle(cases)
        pairs = []
        for case in cases:
            arms = list(ARMS)
            order.shuffle(arms)
            pairs.append({arm: _trial(case, arm, reader, make_model) for arm in arms})
        return _summarize(pairs)

    return {
        "schema": "relay.controls.v1",
        "settings": {
            "model": "injected" if model_factory is not None else "none",
            "seed": seed,
            "temperature": temperature,
            "order_seed": ORDER_SEED,
            "reader": "local_hybrid_guarded_only",
            "expert": False,
            "public_digest": sha256(PUBLIC.read_bytes()).hexdigest(),
            "revisions": {c.key: c.digest[:12] for c in cards},
        },
        "public": cohort(load_cases(PUBLIC)),
        "repeat": cohort([p.repeat for p in groups()]),
    }


if __name__ == "__main__":
    output = experiment()
    print(json.dumps(output, indent=2, allow_nan=False))
    if any(output[c]["arms"][a]["errors"] for c in ("public", "repeat") for a in ARMS):
        raise SystemExit(2)
