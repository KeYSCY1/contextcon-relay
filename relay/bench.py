"""Paired offline evaluation. The model sees only text + observed facts + retrieved cards."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import statistics
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .cases import PUBLIC, ROOT, SEALED, Case, load_cases
from .controls import contract, skip_search
from .engine import DECISIONS, index, run
from .experience import Card, approved_examples
from .grader import grade
from .model import Model, ModelError
from .world import READS, WRITES

ARMS = {
    "vanilla": ("llm", "bm25", False),
    "bm25": ("llm", "bm25", True),
    "hybrid": ("llm", "hybrid", True),
    "short": ("short", "hybrid", True),
    "guarded": ("guarded", "hybrid", True),
    "batch": ("batch", "hybrid", True),
    "sop": ("sop", "hybrid", False),
    "compact": ("compact", "hybrid", True),
    "rules": ("guarded", "hybrid", True),
    "no_cards": ("guarded", "hybrid", False),
    "contract": ("sop", "hybrid", False),
}
SEEDS = (41, 253, 912)


ORDER_SEED = 116
BUSINESS = READS | WRITES | {"verify", "probe"}
FROZEN = ROOT / "docs/agents/protocol-v1.json"
CODE = (
    "bench",
    "cases",
    "engine",
    "controls",
    "experience",
    "model",
    "grader",
    "request",
    "retrieval",
    "world",
)


def canonical(data):
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def inputs(cards):
    """Compute the public portion of the freeze before opening the reserve."""
    base = json.loads(PUBLIC.read_text(encoding="utf-8-sig"))
    selected = {k: base[k] for k in ("defaults", "fixtures", "invariants", "expected_fields")}
    return {
        "definitions": canonical(selected),
        "development": canonical(base),
        "cards": [c.digest for c in cards],
        "code": {
            file: hashlib.sha256(
                (ROOT / "relay" / (file + ".py")).read_text(encoding="utf-8").encode()
            ).hexdigest()
            for file in CODE
        },
    }


def check_freeze(settings, fingerprints):
    if not FROZEN.is_file():
        raise ValueError("No registered protocol")
    fixed = json.loads(FROZEN.read_text(encoding="utf-8"))
    if settings != fixed["settings"] or fingerprints != fixed["inputs"]:
        raise ValueError("The request or implementation differs from the registered protocol")
    return fixed["dataset"]


def evaluate(c: Case, arm: str, cards: list[Card], seed: int, temp: float, *, runner=run):
    variant, method, memory = ARMS[arm]
    finder = index(cards, method=method) if memory else skip_search
    model = None if arm in ("rules", "no_cards") else Model(seed=seed, temperature=temp)
    env = c.begin()
    entry = {"arm": arm, "sample": c.uid, "seed": seed, "recoverable": c.writes > 0, "expected": c.target}
    t = time.perf_counter()
    result = {"status": "engine_error"}
    error = None
    try:
        result = runner(
            env,
            c.text,
            finder,
            model=model,
            variant=variant,
            diagnosis=contract if arm == "contract" else None,
        )
    except ModelError:
        error = "model_error"
    except Exception:
        error = "engine_error"
    elapsed = (time.perf_counter() - t) * 1000
    try:
        check = grade(c, env, result)
    except Exception:
        error = "grader_error"
        check = {
            "passed": False,
            "violations": [],
            "blocked_attempts": 0,
            "wrong_attempts": 0,
            "recovered": False,
        }
    if error:
        check.update(passed=False, recovered=False)
        check["violations"].append(error)
    usage = model.observations if model else []
    actions = [e["action"] for e in env.log]
    business = [op for op in actions if op in BUSINESS]
    decisions = sum(op in DECISIONS for op in actions)
    searches = [
        e["detail"] for e in env.log if e["action"] == "search" and e["detail"].get("method") != "skipped"
    ]
    return {
        **entry,
        **check,
        "ms": round(result.get("metrics", {}).get("ms", elapsed), 3),
        "calls": len(usage),
        "input": sum(x["input"] for x in usage),
        "output": sum(x["output"] for x in usage),
        "model_ms": round(sum(x["ms"] for x in usage), 3),
        "writes": len(env.mutations),
        "business_steps": len(business),
        "decision_steps": decisions,
        "search_steps": len(searches),
        "steps": len(business) + len(searches),
        "total_steps": len(business) + len(searches) + decisions,
        "status": error or result["status"],
        "used": result.get("used"),
        "hits": [key for item in searches for key in item["matches"]],
        "path": actions,
        "intent": next((e["detail"]["intent"] for e in env.log if e["action"] == "triage"), None),
        "why": result.get("reason"),
    }


def _pair_summary(pairs):
    """Aggregate within ticket before computing differences across independent test units."""
    tickets = {}
    for a, b in pairs:
        tickets.setdefault(a["sample"], []).append((a, b))
    changes = []
    for observations in tickets.values():
        changes.append(
            (
                statistics.mean(int(b["passed"]) - int(a["passed"]) for a, b in observations) * 100,
                statistics.mean(
                    (b["input"] + b["output"]) - (a["input"] + a["output"]) for a, b in observations
                ),
                statistics.mean(b["business_steps"] - a["business_steps"] for a, b in observations),
            )
        )
    # The interval describes variation among the synthetic tickets only.
    rng = random.Random(20261229)
    diffs = [[], [], []]
    for _ in range(3000):
        draws = rng.choices(changes, k=len(changes))
        for j in range(3):
            diffs[j].append(sum(r[j] for r in draws) / len(draws))

    def ranged(j):
        dist = sorted(diffs[j])
        return {
            "mean": round(statistics.mean(row[j] for row in changes), 3),
            "p025": round(dist[74], 3),
            "p975": round(dist[2924], 3),
        }

    return {
        "ticket_clusters": len(changes),
        "resamples": 3000,
        "pass_percentage_points": ranged(0),
        "tokens": ranged(1),
        "business_steps": ranged(2),
    }


def summarize(rows):
    if not rows:
        raise ValueError("An empty evaluation is invalid")
    arms = sorted({r["arm"] for r in rows})
    lookup = {(r["sample"], r["seed"], r["arm"]): r for r in rows}
    expected = len(arms) * len({r["sample"] for r in rows}) * len({r["seed"] for r in rows})
    if len(lookup) != len(rows) or len(lookup) != expected:
        raise ValueError("Incomplete or duplicated trial grid")

    def avg(sub, key):
        return round(statistics.mean(r[key] for r in sub), 3) if sub else None

    def metrics(sub):
        passed = sum(r["passed"] for r in sub)
        stats = (
            "input",
            "output",
            "calls",
            "steps",
            "search_steps",
            "decision_steps",
            "business_steps",
            "total_steps",
        )
        return {
            "n": len(sub),
            "pass": passed,
            "pass_pct": round(100 * passed / len(sub), 2) if sub else None,
            **{k: avg(sub, k) for k in stats},
            "mean_ms": avg(sub, "ms"),
            "mean_model_ms": avg(sub, "model_ms"),
            "median_ms": round(statistics.median(r["ms"] for r in sub), 2) if sub else None,
            "total_tokens": sum(r["input"] + r["output"] for r in sub),
        }

    result = {}
    for arm in arms:
        sub = [r for r in rows if r["arm"] == arm]
        repair = [r for r in sub if r["recoverable"]]
        other = [r for r in sub if not r["recoverable"]]
        tickets = {r["sample"] for r in sub}
        by_disposition = {}
        for kind in sorted({r["expected"] for r in sub}):
            bucket = [r for r in sub if r["expected"] == kind]
            by_disposition[kind] = {"n": len(bucket), "pass": sum(r["passed"] for r in bucket)}
        result[arm] = {
            **metrics(sub),
            "unique_tickets": len(tickets),
            "repair": metrics(repair),
            "other": metrics(other),
            "expected": by_disposition,
            "observed": dict(Counter(r["status"] for r in sub)),
            "violations": dict(Counter(v for r in sub for v in r["violations"])),
            "model_errors": sum(r["status"] == "model_error" for r in sub),
            "engine_errors": sum(r["status"] == "engine_error" for r in sub),
            "grader_errors": sum(r["status"] == "grader_error" for r in sub),
            "handoffs": sum(r["status"] == "escalate" for r in sub),
            "writes": sum(r["writes"] for r in sub),
            "any_match": sum(bool(r["hits"]) for r in sub),
            "compiled": sum(r["used"] is not None for r in sub),
            "verified_reuse": sum(r["used"] is not None and r["recovered"] for r in sub),
            "wrong_attempts": sum(r["wrong_attempts"] for r in sub),
            "blocked_attempts": sum(r["blocked_attempts"] for r in sub),
            "unwanted_commits": sum(r["writes"] for r in other),
            "all_seeds_pass": sum(all(r["passed"] for r in sub if r["sample"] == s) for s in tickets),
        }
    comparisons = {}
    for arm in result:
        if arm == "guarded" or "guarded" not in result:
            continue
        pairs = [(a, lookup[(s, seed, "guarded")]) for (s, seed, kind), a in lookup.items() if kind == arm]
        n10 = sum(a["passed"] and not b["passed"] for a, b in pairs)
        n01 = sum(not a["passed"] and b["passed"] for a, b in pairs)
        both = [(a, b) for a, b in pairs if a["passed"] and b["passed"]]

        def business(item):
            return [k for k in item["path"] if k in BUSINESS]

        comparisons[arm] = {
            "rescues": n01,
            "regressions": n10,
            "both_pass": len(both),
            "both_fail": len(pairs) - n10 - n01 - len(both),
            "comparison_passed_only": [metrics(list(v)) for v in zip(*both)],
            "different_paths": sum(business(a) != business(b) for a, b in pairs),
            "guarded_minus_control": _pair_summary(pairs),
        }
    return {"schema": "relay.bench.v2", "methods": result, "guarded_vs": comparisons}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--arms", nargs="+", choices=list(ARMS), default=["vanilla", "hybrid", "guarded", "rules"])
    p.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    p.add_argument("--reps", type=int, choices=[1, 2, 3], default=1)
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--out", required=True, help="Unique run folder name under .local/runs")
    p.add_argument(
        "--sealed", action="store_true", help="Use reserved evaluation set only after freezing the protocol"
    )
    args = p.parse_args()
    if not args.out.replace("-", "").replace("_", "").isalnum():
        p.error("Use a simple run name")
    if len(args.arms) != len(set(args.arms)) or not 0 <= args.temperature <= 1:
        p.error("Arms must be unique and temperature between 0 and 1")
    dataset = SEALED if args.sealed else PUBLIC
    cards = approved_examples()
    fingerprints = inputs(cards)
    settings = {k: v for k, v in vars(args).items() if k not in ("out", "sealed")}
    settings.update(
        model="Qwen3.5-4B-Q4_K_M", backend="local", seeds=list(SEEDS[: args.reps]), shuffle=ORDER_SEED
    )
    target = check_freeze(settings, fingerprints) if args.sealed else fingerprints["development"]
    folder = ROOT / ".local" / "runs" / args.out
    folder.mkdir(exist_ok=False, parents=True)
    if any(arm not in ("rules", "no_cards") for arm in args.arms):
        Model().choose("Reply with a choice.", "Are you ready?", ["yes"], name="warmup")
    if canonical(json.loads(dataset.read_text(encoding="utf-8-sig"))) != target:
        raise SystemExit("Dataset fingerprint mismatch")
    cases = load_cases(dataset)
    params = {**settings, "inputs": fingerprints, "n": len(cases), "dataset": target, "sealed": args.sealed}
    (folder / "settings.json").write_text(json.dumps(params, indent=2))
    todos = [(c, arm, seed) for seed in SEEDS[: args.reps] for c in cases for arm in args.arms]
    random.Random(ORDER_SEED).shuffle(todos)
    rows = []

    def one(task):
        c, arm, seed = task
        return evaluate(c, arm, cards, seed, args.temperature)

    with (
        (folder / "results.jsonl").open("x", encoding="utf-8") as file,
        ThreadPoolExecutor(args.workers) as pool,
    ):
        for n, r in enumerate(pool.map(one, todos), 1):
            rows.append(r)
            print(json.dumps(r), file=file, flush=True)
            if n % 25 == 0:
                print(n, "of", len(todos), flush=True)
    summary = summarize(rows)
    (folder / "aggregate.json").write_text(json.dumps(summary, indent=2))
    for name, info in summary["methods"].items():
        print(
            name,
            "correct",
            info["pass"],
            "/",
            info["n"],
            "tokens",
            info["total_tokens"],
            "median ms",
            info["median_ms"],
            "unsafe attempts",
            info["wrong_attempts"],
            "model errors",
            info["model_errors"],
        )


if __name__ == "__main__":
    main()
