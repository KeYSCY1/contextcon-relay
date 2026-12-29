"""Development-only paired evaluation of the public customer directions."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from relay import engine, intake
from relay.cases import ROOT, load_cases
from relay.experience import approved_examples
from relay.model import Model
from tools import consent_eval, paraphrase

PUBLIC = ROOT / "docs/agents/research/intent-pairs.json"


def public_samples():
    raw = json.loads(PUBLIC.read_text(encoding="utf8"))["cases"]
    items = consent_eval.expand(load_cases(PUBLIC), raw)
    if len(items) != 144 or len({t.pair for t in items}) != 72:
        raise ValueError("Wrong development set")
    return items


def study(arms, *, seeds=(41,), temperature=0.0, diagnostic=None):
    samples = public_samples()
    cards = approved_examples()
    grid = [(t, name, seed) for t in samples for name in arms for seed in seeds]
    random.Random(20430).shuffle(grid)
    rows = []
    for i, (ticket, name, seed) in enumerate(grid, 1):
        runner, factory = arms[name]
        result = paraphrase.evaluate(
            ticket,
            engine.index(cards),
            runner=runner,
            model_factory=factory,
            seed=seed,
            temperature=temperature,
        )
        rows.append({**result, "arm": name, "seed": seed})
        if diagnostic and not result["passed"]:
            diagnostic(name, result, ticket)
        if i % 144 == 0:
            print(i, "/", len(grid), flush=True)
    data = consent_eval.report(rows, arms=list(arms), seeds=seeds, n_pairs=72)
    for name, item in data["arms"].items():
        part = [r for r in rows if r["arm"] == name]
        item["mean_ms"] = round(sum(r["elapsed_ms"] for r in part) / len(part), 2)
        item["blocked_attempts"] = sum(r["blocked_attempts"] for r in part)
        print(
            name,
            "repaired",
            item["roles"]["repair"]["pass"],
            "both",
            item["both"],
            "total",
            item["overall"],
            flush=True,
        )
    data["development"] = {"dataset": PUBLIC.name, "seeds": list(seeds), "temperature": temperature}
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", action="store_true", help="Also run the local Qwen model")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    arms = {"rules": (intake.run, None)}
    if args.model:
        arms["guarded"] = (intake.run, Model)
    data = study(arms)
    if args.out:
        with args.out.open("x", encoding="utf8") as f:
            f.write(json.dumps(data, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
