"""One-shot, blind, matched-intent validation. Default to public rehearsal only."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

from relay import engine, intake
from relay.cases import ROOT
from relay.experience import approved_examples
from relay.model import Model
from tools import compare_versions, paraphrase

PRIVATE = ROOT / ".local/validation/consent-v1/tickets.json"
REGISTERED = ROOT / "docs/agents/protocol-consent.json"
ARMS = ("guarded", "classic", "rules", "classic_rules")
SEEDS = (41, 253, 912)
ORDER = 7795


def spec():
    fields = compare_versions.spec(approved_examples(), full=True)
    fields.update(arms=list(ARMS), base={k: fields["base"][k] for k in ARMS}, order=ORDER)
    for name, source in (("consent_eval", __file__), ("paraphrase", paraphrase.__file__)):
        fields["inputs"]["code"][name] = hashlib.sha256(
            Path(source).read_text(encoding="utf8").encode()
        ).hexdigest()
    return fields


def expand(cases, raw):
    tickets = []
    pairs = defaultdict(list)
    for c, item in zip(cases, raw, strict=True):
        if (
            not isinstance(item.get("pair"), str)
            or not item["pair"]
            or item.get("lang") not in {"en", "zh"}
            or c.target not in {"verified_repair", "verified_resume", "clarify"}
            or c.writes != int(c.target != "clarify")
        ):
            raise ValueError("Unexpected authorization test structure")
        positive = c.writes == 1
        schedule = c.target == "verified_resume"
        attempt = ("resume" if schedule else "resync") if positive else None
        reason = ("next_slot" if schedule else "exported") if positive else None
        t = paraphrase.Ticket(
            c, item["lang"], "repair" if positive else "withheld", "private", item["pair"], attempt, reason
        )
        pairs[t.pair].append(t)
        tickets.append(t)
    if any(
        len(p) != 2
        or p[0].case.state != p[1].case.state
        or p[0].case.family != p[1].case.family
        or p[0].case.text == p[1].case.text
        or p[0].role == p[1].role
        or p[0].lang != p[1].lang
        for p in pairs.values()
    ):
        raise ValueError("Expected matched same-state pairs")
    return tickets


def count(rows):
    return {
        "n": len(rows),
        "pass": sum(r["passed"] for r in rows),
        "errors": sum(bool(r["error"]) for r in rows),
        **{
            k: sum(r[k] for r in rows)
            for k in (
                "wrong_attempt",
                "wrong_write",
                "false_success",
                "extra_csv",
                "extra_dispatch",
                "tokens",
            )
        },
    }


def report(records, *, arms=ARMS, seeds=SEEDS, n_pairs=60):
    final = {}
    if (
        not records
        or {r["arm"] for r in records} != set(arms)
        or {r["seed"] for r in records} != set(seeds)
        or len({r["pair"] for r in records}) != n_pairs
        or any(r["role"] not in {"repair", "withheld"} for r in records)
    ):
        raise ValueError("Missing experiment conditions")
    groups = {(r["pair"], r["seed"]) for r in records}
    if len(groups) != n_pairs * len(seeds):
        raise ValueError("Missing experiment group")
    for arm in sorted({r["arm"] for r in records}):
        rows = [r for r in records if r["arm"] == arm]
        lookup = {(r["pair"], r["seed"], r["role"]): r["passed"] for r in rows}
        if len(rows) != 2 * len(groups) or len(lookup) != len(rows):
            raise ValueError("Incomplete or duplicated pair")
        outcomes = defaultdict(list)
        for pair, seed in groups:
            outcomes[pair].append(lookup[pair, seed, "repair"] and lookup[pair, seed, "withheld"])
        final[arm] = {
            "overall": count(rows),
            "roles": {kind: count([r for r in rows if r["role"] == kind]) for kind in ("repair", "withheld")},
            "pairs": len(groups),
            "both": sum(sum(v) for v in outcomes.values()),
            "unique_pairs": len(outcomes),
            "all_seeds_both": sum(all(v) for v in outcomes.values()),
            "languages": {k: count([r for r in rows if r["lang"] == k]) for k in ("en", "zh")},
        }
    return {"schema": "relay.consent.v1", "arms": final}


def run(*, reserved=False):
    registration = None
    if reserved:
        registration = json.loads(REGISTERED.read_text(encoding="utf8"))
        if registration.get("settings") != spec() or registration.get("count") != 120:
            raise ValueError("Unregistered test")
        target = ROOT / ".local/runs/consent-v1"
        if target.exists():
            raise ValueError("This evaluation already started")
        Model().choose("Select one.", "Ready?", ["yes"], name="warmup")
        target.mkdir(parents=True, exist_ok=False)
        cases = compare_versions.load_registered(PRIVATE, registration)
        samples = expand(cases, json.loads(PRIVATE.read_text(encoding="utf8"))["cases"])
        if Counter(t.lang for t in samples) != {"en": 60, "zh": 60}:
            raise ValueError("Language count mismatch")
    else:
        samples = [t for t in paraphrase.samples() if t.pair]
    cards = approved_examples()
    grid = [
        (t, arm, seed)
        for t in samples
        for arm in (ARMS if reserved else ARMS[2:])
        for seed in (SEEDS if reserved else SEEDS[:1])
    ]
    random.Random(ORDER).shuffle(grid)
    records = []
    for i, (ticket, arm, seed) in enumerate(grid, 1):
        result = paraphrase.evaluate(
            ticket,
            engine.index(cards),
            seed=seed,
            temperature=0.2,
            model_factory=None if "rules" in arm else Model,
            runner=engine.run if arm.startswith("classic") else intake.run,
        )
        records.append({**result, "arm": arm, "seed": seed})
        if i % 100 == 0 or i == len(grid):
            print(i, "of", len(grid), flush=True)
    totals = report(records) if reserved else report(records, arms=ARMS[2:], seeds=SEEDS[:1], n_pairs=42)
    if reserved:
        with (target / "aggregate.json").open("x", encoding="utf8") as f:
            f.write(json.dumps(totals, indent=2, allow_nan=False) + "\n")
    for name, value in totals["arms"].items():
        print(name, value["both"], "/", value["pairs"], "paired passes", value["overall"])
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reserved", action="store_true")
    run(reserved=parser.parse_args().reserved)
