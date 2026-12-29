"""Does retrieval help when an engineer pre-implements every known repair?

This is an independent, entirely local comparison. Use --model to include
loopback inference. With no flags the program exercises deterministic rules.
"""

import argparse
import json
from pathlib import Path
from random import Random

from relay import bench, controls, intake
from relay.cases import load_cases
from relay.experience import approved_examples
from relay.pairs import groups

SEED = 41


def measure(case, arm, cards, *, model):
    def runner(env, question, finder, **opts):
        if not model:
            opts["model"] = None
        return intake.run(env, question, finder, **opts)

    r = bench.evaluate(case, arm, cards, SEED, 0.0, runner=runner)
    return {
        "error": r["status"].endswith("_error"),
        "repair": r["recoverable"],
        "business_path": [name for name in r["path"] if name in bench.BUSINESS],
        "tokens": r["input"] + r["output"],
        "steps": r["total_steps"],
        **{
            name: r[name]
            for name in (
                "passed",
                "status",
                "wrong_attempts",
                "blocked_attempts",
                "writes",
                "calls",
                "model_ms",
                "ms",
                "business_steps",
                "decision_steps",
                "search_steps",
            )
        },
    }


def experiment(*, model=False):
    cards = approved_examples()
    rng = Random(controls.ORDER_SEED)

    def cohort(cases):
        rng.shuffle(cases)
        results = []
        for case in cases:
            arms = list(controls.ARMS)
            rng.shuffle(arms)
            results.append({k: measure(case, k, cards, model=model) for k in arms})
        return controls._summarize(results)

    return {
        "schema": "relay.controls.v2",
        "settings": {
            "model": "Qwen3.5-4B-Q4_K_M" if model else "none",
            "seed": SEED,
            "temperature": 0.0,
            "order_seed": controls.ORDER_SEED,
            "reader": "local_hybrid_guarded_only",
            "expert": False,
            "intake": "grounded-v2",
            "public_digest": bench.inputs(cards)["development"],
            "revisions": {c.key: c.digest[:12] for c in cards},
        },
        "public": cohort(load_cases()),
        "repeat": cohort([p.repeat for p in groups()]),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    if args.out and args.out.exists():
        parser.error("Select a fresh file name")
    data = experiment(model=args.model)
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2, allow_nan=False) + "\n")
    failed = False
    for group in ("public", "repeat"):
        for name, stats in data[group]["arms"].items():
            print(
                group,
                name,
                stats["passed"],
                "/",
                stats["n"],
                "tokens",
                stats["observed_tokens"],
                "steps",
                stats["mean"]["steps"],
                "errors",
                stats["errors"],
            )
            failed |= bool(stats["errors"])
    if failed:
        raise SystemExit(2)
