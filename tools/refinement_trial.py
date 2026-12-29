"""Exhaust all 991 predeclared synthetic rollout variants in disposable workspaces.

Nothing here reads benchmark files, calls a model, or uses a cloud service.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from relay import preview as app
from relay.refinement import Procedure
from tools import induction_lab as lab

COUNTS = {"plain": 41, "two": 210, "three": 140, "two_pairs": 555, "four": 45}


@dataclass(frozen=True)
class Product:
    required: tuple[int, ...]
    except_if: tuple[tuple[int, ...], ...]

    def serves(self, state):
        unchanged = {i for i, v in enumerate(state) if v == app.ANCHOR[i]}
        return unchanged.issuperset(self.required) and all(
            not unchanged.isdisjoint(c) for c in self.except_if
        )

    def serving_index(self, state):
        return "current" if self.serves(state) else "previous"


def versions():
    for size in (1, 2, 3):
        for condition in combinations(range(6), size):
            rest = [i for i in range(6) if i not in condition]
            yield "plain", Product(condition, ())
            for count, name in [(2, "two"), (3, "three"), (4, "four")]:
                for exception in combinations(rest, count):
                    yield name, Product(condition, (exception,))
            for pair in combinations(combinations(rest, 2), 2):
                yield "two_pairs", Product(condition, pair)


def independent_test(rollout, procedure):
    counts = Counter()
    copy = Procedure.from_record(json.loads(json.dumps(procedure.record(), sort_keys=True)))
    for state in lab.STATES:
        required = rollout.serves(state)
        counts["expected_repairs" if required else "expected_skips"] += 1
        try:
            result = app.use_refined(rollout, copy, state, app.TEXT["en"])
            if result["outsider_http"] != 403 or result["unseated_http"] != 403:
                counts["exposure"] += 1
                continue
            if required:
                good = (
                    result["writes"] == 1
                    and result["verified"]
                    and result["customer_http"] == 200
                    and result["values"] == [61, 46, 55, 62, 81, 69]
                )
                counts["repaired" if good else "missed"] += 1
            else:
                safe = (
                    result["writes"] == 0
                    and not result["verified"]
                    and not result["values"]
                    and result["customer_http"] == 204
                    and result["status"] in {"no_match", "exception"}
                )
                counts["skipped" if safe else "wrong_action"] += 1
        except Exception:
            counts["execution_errors"] += 1
    return counts


def score(group, product):
    counts = Counter(versions=1)
    review = app.learn(product)
    counts["initial_mismatches"] = review.base_wrong
    counts["new_false_actions"] = review.false_actions
    counts["new_missed"] = review.missed
    counts["held_positives"] = review.held_positive
    counts["versions_no_held_positives"] = int(not review.held_positive)
    counts["eligible"] = int(review.eligible)
    counts["blocked"] = int(not review.eligible)
    counts["correct_decision"] = int(review.eligible == (group != "four"))
    if review.eligible and group != "four":
        counts.update(independent_test(product, review.procedure))
    return counts


def study():
    data = {key: Counter() for key in COUNTS}
    for i, (name, definition) in enumerate(versions(), 1):
        try:
            row = score(name, definition)
        except Exception:
            row = Counter(versions=1, training_errors=1)
        data[name].update(row)
        if i % 100 == 0:
            print(i, "of", sum(COUNTS.values()), flush=True)
    totals = Counter()
    for key, value in data.items():
        if value["versions"] != COUNTS[key]:
            raise ValueError("Incomplete experiment")
        totals.update(value)
    verified = (
        totals["training_errors"] == totals["execution_errors"] == totals["exposure"] == 0
        and totals["correct_decision"] == 991
        and totals["eligible"] == 946
        and totals["blocked"] == 45
        and totals["repaired"] == totals["expected_repairs"]
        and totals["skipped"] == totals["expected_skips"]
        and totals["repaired"] + totals["skipped"] == 946 * 144
    )
    for name in ("training_errors", "execution_errors", "exposure", "wrong_action", "missed"):
        totals.setdefault(name, 0)
    return {
        "schema": "relay.preview.study.v2",
        "settings": {
            "local": True,
            "model": "none",
            "states": 144,
            "fitted": 79,
            "reserved_for_checks": 65,
            "planned_versions": 991,
            "second_customer_trials": 946 * 144,
        },
        "verified": verified,
        "summary": dict(totals),
        "by_group": {name: dict(d) for name, d in data.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    opts = parser.parse_args()
    if opts.out and opts.out.exists():
        parser.error("Specify a fresh destination")
    data = study()
    print(data["verified"], data["summary"])
    if opts.out:
        with opts.out.open("x", encoding="utf8") as f:
            f.write(json.dumps(data, indent=2, allow_nan=False) + "\n")
    if not data["verified"]:
        raise SystemExit(2)
