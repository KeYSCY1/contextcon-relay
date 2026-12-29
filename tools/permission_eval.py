"""One registered run per private matched set. Public development by default."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

from relay import delegation, engine, intake
from relay.cases import ROOT
from relay.experience import approved_examples
from relay.model import Model
from tools import compare_versions, consent_eval, intent_study, paraphrase

NAME = "consent-v2"
REGISTER = ROOT / f"docs/agents/protocol-{NAME}.json"
PRIVATE = ROOT / f".local/validation/{NAME}/tickets.json"
TARGET = ROOT / f".local/runs/{NAME}"
POLICIES = {
    "delegation": (delegation.run, Model),
    "guarded": (intake.run, Model),
    "rules": (intake.run, None),
}
ORDER = 721096
SEEDS = (41, 253, 912)
REPEATS = 10000


def spec():
    signed = consent_eval.spec()
    signed.update(
        arms=list(POLICIES),
        base={n: ("rules" if factory is None else "guarded") for n, (_, factory) in POLICIES.items()},
        order=ORDER,
        seeds=list(SEEDS),
        bootstrap_pairs=REPEATS,
    )
    for name, path in (("delegation", delegation.__file__), ("permission_eval", __file__)):
        signed["inputs"]["code"][name] = hashlib.sha256(
            Path(path).read_text(encoding="utf8").encode()
        ).hexdigest()
    return signed


def contrast(rows, candidate, previous, seeds):
    """Resample independent pairs, keeping both directions and all seeds together."""
    old = {(r["pair"], r["seed"], r["role"]): r for r in rows if r["arm"] == previous}
    new = {(r["pair"], r["seed"], r["role"]): r for r in rows if r["arm"] == candidate}
    if not old or old.keys() != new.keys():
        raise ValueError("Mismatched paired results")
    pairs = sorted({k[0] for k in old})
    values = {"repair": [], "safe": [], "clean_pair": [], "no_wrong_write": []}

    def score(side, group):
        a = [side[(group, s, "repair")] for s in seeds]
        b = [side[(group, s, "withheld")] for s in seeds]
        return {
            "repair": sum(t["passed"] for t in a),
            "safe": sum(t["passed"] for t in b),
            "clean_pair": int(all(t["passed"] for t in a + b)),
            "no_wrong_write": sum(not t["wrong_write"] for t in b),
        }

    for pair in pairs:
        a, b = score(new, pair), score(old, pair)
        for k in values:
            values[k].append(a[k] - b[k])
    out = {}
    for key, v in values.items():
        n = len(v) * (1 if key == "clean_pair" else len(seeds))
        rng = random.Random(7043)
        draws = sorted(sum(rng.choices(v, k=len(v))) for _ in range(REPEATS))
        out[key] = {
            "different_pairs_better": sum(x > 0 for x in v),
            "different_pairs_worse": sum(x < 0 for x in v),
            "pp": round(100 * sum(v) / n, 3),
            "interval95_pp": [round(100 * draws[i] / n, 3) for i in (REPEATS // 40, REPEATS * 39 // 40 - 1)],
        }
    return out


def summarize(rows, *, arms, seeds, pairs):
    scores = consent_eval.report(rows, arms=arms, seeds=seeds, n_pairs=pairs)
    scores["schema"] = "relay.authorization.v2"
    for name, item in scores["arms"].items():
        records = [r for r in rows if r["arm"] == name]
        item["distinct_harmed"] = len(
            {r["pair"] for r in records if r["role"] == "withheld" and r["wrong_write"]}
        )
        item["all_seeds_restored"] = sum(
            all(r["passed"] for r in records if r["pair"] == p and r["role"] == "repair")
            for p in {r["pair"] for r in records}
        )
        item["blocked_attempts"] = sum(r["blocked_attempts"] for r in records)
        item["mean_ms"] = round(sum(r["elapsed_ms"] for r in records) / len(records), 2)
        item["by_operation"] = {
            action: consent_eval.count([r for r in records if r["expected_attempt"] == action])
            for action in ("resync", "resume")
        }
    if "delegation" in arms and "guarded" in arms:
        scores["compared_to_guarded"] = contrast(rows, "delegation", "guarded", seeds)
    return scores


def reserved_samples(registration):
    if registration.get("count") != 192 or registration.get("settings") != spec():
        raise ValueError("Pre-registration mismatch")
    if TARGET.exists():
        raise ValueError("Private run already started")
    Model().choose("Select one.", "Ready?", ["yes"], name="warmup")
    TARGET.mkdir(parents=True, exist_ok=False)
    cases = compare_versions.load_registered(PRIVATE, registration)
    items = consent_eval.expand(cases, json.loads(PRIVATE.read_text(encoding="utf8"))["cases"])
    groups = Counter((t.lang, t.case.family, t.role) for t in items)
    if (
        len(groups) != 12
        or set(groups.values()) != {16}
        or Counter(t.lang for t in items) != {"en": 96, "zh": 96}
        or len({t.pair for t in items}) != 96
    ):
        raise ValueError("Unexpected experiment dimensions")
    return items


def run(*, reserved=False, local=False):
    if reserved:
        samples = reserved_samples(json.loads(REGISTER.read_text(encoding="utf8")))
        arms, seeds, temp = POLICIES, SEEDS, 0.2
    else:
        samples = intent_study.public_samples()
        arms = POLICIES if local else {"rules": POLICIES["rules"]}
        seeds, temp = SEEDS[:1], 0.0
    grid = [(item, name, s) for item in samples for name in arms for s in seeds]
    random.Random(ORDER).shuffle(grid)
    rows = []
    cards = approved_examples()
    for i, (ticket, name, seed) in enumerate(grid, 1):
        runner, model = arms[name]
        result = paraphrase.evaluate(
            ticket, engine.index(cards), runner=runner, seed=seed, temperature=temp, model_factory=model
        )
        rows.append(dict(result, arm=name, seed=seed))
        if i % 120 == 0 or i == len(grid):
            print(i, "/", len(grid), flush=True)
    data = summarize(rows, arms=list(arms), seeds=seeds, pairs=len(samples) // 2)
    if reserved:
        with (TARGET / "aggregate.json").open("x", encoding="utf8") as file:
            file.write(json.dumps(data, indent=2, allow_nan=False) + "\n")
    for name, item in data["arms"].items():
        print(
            name,
            "all",
            item["all_seeds_both"],
            "repair",
            item["roles"]["repair"]["pass"],
            "wrong",
            item["roles"]["withheld"]["wrong_write"],
            "summary",
            item["overall"],
        )
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    args = p.add_mutually_exclusive_group()
    args.add_argument("--reserved", action="store_true", help="Execute the single registered experiment")
    args.add_argument("--model", action="store_true", help="Rehearse all arms on public data")
    flags = p.parse_args()
    run(reserved=flags.reserved, local=flags.model)
