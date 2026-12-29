"""Compare request policies and memory conditions with identical tool replay.

python -B -m tools.compare_versions --out fresh-name uses public development
tickets only. A private, single-use evaluation additionally needs the registered
file, protocol and local model. It is never selected from an environment variable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from relay import bench, engine, intake
from relay.cases import PUBLIC, ROOT, load_cases
from relay.experience import approved_examples
from relay.model import Model

BASES = {
    "guarded": "guarded",
    "classic": "guarded",
    "classic_rules": "rules",
    "compact": "compact",
    "contract": "contract",
    "hybrid": "hybrid",
    "sop": "sop",
    "vanilla": "vanilla",
    "rules": "rules",
    "no_cards": "no_cards",
    "batch": "batch",
}
REGISTERED = ROOT / "docs/agents/protocol-v2.json"
PRIVATE = ROOT / ".local/validation/v2/tickets.json"
RUNS = ROOT / ".local/runs"
SEEDS = (41, 253, 912)
ORDER = 7721


def spec(cards, *, full):
    mixed = bench.inputs(cards)
    for name, path in {"intake": ROOT / "relay/intake.py", "compare_versions": Path(__file__)}.items():
        mixed["code"][name] = hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()
    return {
        "arms": list(BASES),
        "base": BASES,
        "seeds": list(SEEDS if full else SEEDS[:1]),
        "order": ORDER,
        "temperature": 0.2 if full else 0.0,
        "model": "Qwen3.5-4B-Q4_K_M",
        "retrieval": "local",
        "workers": 1,
        "inputs": mixed,
    }


def register_check(actual, registration):
    if registration.get("settings") != actual:
        raise ValueError("Unregistered implementation or parameters")
    if registration.get("count") != 104 or any(
        len(registration.get(k, "")) != 64 for k in ("dataset", "expanded")
    ):
        raise ValueError("Incomplete dataset registration")


def load_registered(path, registration):
    if bench.canonical(json.loads(path.read_text(encoding="utf-8"))) != registration["dataset"]:
        raise ValueError("Dataset fingerprint mismatch")
    cases = load_cases(path)
    if (
        len(cases) != registration["count"]
        or bench.canonical([asdict(c) for c in cases]) != registration["expanded"]
    ):
        raise ValueError("Expanded cases do not match the registration")
    return cases


def compare(case, arm, cards, seed, temp):
    runner = engine.run if arm.startswith("classic") else intake.run
    row = bench.evaluate(case, BASES[arm], cards, seed, temp, runner=runner)
    return {**row, "arm": arm}


def report(rows):
    summary = bench.summarize(rows)
    # These are conditional business outcomes. They never mask missing
    # diagnosis, wrong refusals, omitted repairs or classifier uncertainty.
    for method, metrics in summary["methods"].items():
        sub = [r for r in rows if r["arm"] == method]
        success = {"verified_repair", "verified_resume", "already_healthy"}
        metrics["unsubstantiated_success_claims"] = sum(
            r["status"] in success and (r["status"] != r["expected"] or "false_success" in r["violations"])
            for r in sub
        )
        metrics["unclear_instead_of_repair"] = sum(r["status"] == "clarify" and r["recoverable"] for r in sub)
        metrics["expected_repairs_missed"] = sum(r["recoverable"] and not r["passed"] for r in sub)
        metrics["outcome_reasons"] = dict(Counter(r["why"] for r in sub if isinstance(r.get("why"), str)))
    return summary


def run(*, reserved=False, out=None):
    cards = approved_examples()
    settings = spec(cards, full=reserved)
    if reserved:
        if out is not None:
            raise ValueError("The reserved output cannot be renamed")
        registration = json.loads(REGISTERED.read_text(encoding="utf8"))
        register_check(settings, registration)
        folder = RUNS / "holdout-v2"
    else:
        if not out or not out.replace("-", "").replace("_", "").isalnum() or out.startswith("holdout"):
            raise ValueError("Use a simple new development run name")
        folder = RUNS / out
    if folder.exists():
        raise ValueError("This evaluation has already been started")
    Model().choose("Reply with a choice.", "Ready?", ["yes"], name="warmup")
    folder.mkdir(parents=True, exist_ok=False)
    cases = load_registered(PRIVATE, registration) if reserved else load_cases(PUBLIC)
    data = {
        **settings,
        "n": len(cases),
        "reserved": reserved,
        "dataset": registration["dataset"] if reserved else settings["inputs"]["development"],
    }
    (folder / "settings.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
    tasks = [(c, arm, seed) for seed in settings["seeds"] for c in cases for arm in settings["arms"]]
    random.Random(ORDER).shuffle(tasks)
    rows = []
    with (folder / "results.jsonl").open("x", encoding="utf8") as logfile:
        for index, (case, arm, seed) in enumerate(tasks, 1):
            row = compare(case, arm, cards, seed, settings["temperature"])
            rows.append(row)
            print(json.dumps(row, allow_nan=False), file=logfile, flush=True)
            if index % 100 == 0 or index == len(tasks):
                print(index, "of", len(tasks), flush=True)
    summary = report(rows)
    (folder / "aggregate.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
    for key, m in summary["methods"].items():
        print(
            key,
            m["pass"],
            "/",
            m["n"],
            "all seeds",
            m["all_seeds_pass"],
            "wrong attempts",
            m["wrong_attempts"],
            "tokens",
            m["total_tokens"],
            "errors",
            sum(m[k + "_errors"] for k in ("grader", "engine", "model")),
        )
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", help="Fresh folder under .local/runs for public cases")
    mode.add_argument("--reserved", action="store_true", help="Run the fixed private protocol once")
    args = p.parse_args()
    run(reserved=args.reserved, out=args.out)


if __name__ == "__main__":
    main()
