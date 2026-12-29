"""Count public request/state pairs and check held-out denominators from receipts only."""

from __future__ import annotations

import json

from relay import cases, pairs
from tests import stress_support
from tools import field_study, intake_study, intent_study, paraphrase, shift_trial

REPORTS = cases.ROOT / "docs/agents"
BLIND = {
    "holdout": "runs/holdout-settings",
    "holdout-v2": "runs/holdout-v2-settings",
    "consent-v1": "protocol-consent",
    "consent-v2": "protocol-consent-v2",
}


def public_groups():
    def case(c):
        return c.text, c.state

    bases = field_study.public_bases()
    return {
        "business": [case(c) for c in cases.load_cases()],
        "stress": [(r["customer_text"], cases.scenario(r["fixture"])) for r in stress_support.samples()],
        "field": [(r.text, bases[r.base].state) for r in field_study.tickets()],
        "scope": [(text, c.state) for c, text, _, _ in intake_study.challenge()],
        "paraphrase": [case(r.case) for r in paraphrase.samples()],
        "intents": [case(r.case) for r in intent_study.public_samples()],
        "early_pairs": [case(c) for p in pairs.groups() for c in (p.first, p.repeat)],
        "shift": [
            case(c)
            for p, negative in shift_trial.dataset().values()
            for c in (p.first, p.repeat, negative.case)
        ],
    }


def receipt_count(registration, result):
    paired = "settings" in registration
    settings = registration["settings"] if paired else registration
    n = registration["count" if paired else "n"]
    seeds = settings["seeds"]
    arms = result["arms" if paired else "methods"]
    if type(n) is not int or n <= 0 or not seeds or len(set(seeds)) != len(seeds):
        raise ValueError("Invalid registered sample size or seeds")
    if not arms or sorted(arms) != sorted(settings["arms"]):
        raise ValueError("Arm list differs from registration")
    for arm in arms.values():
        tickets = 2 * arm["unique_pairs"] if paired else arm["unique_tickets"]
        runs = arm["overall"]["n"] if paired else arm["n"]
        if tickets != n or runs != n * len(seeds):
            raise ValueError("Arm disagrees with the registered ticket or run count")
        if paired and arm["pairs"] * 2 != runs:
            raise ValueError("Incomplete pair")
    return {"tickets": n, "runs": n * len(arms) * len(seeds)}


def workflow_count(registration, result):
    """A workflow includes its own review turns, so it is distinct from a single pass."""
    settings = registration["settings"]
    count, pairs = settings["count"], settings["pairs"]
    if (
        result.get("schema") != "relay.editor.v1"
        or result.get("cohort") != "editor-v1"
        or not result.get("model")
        or result.get("pairs") != pairs
        or result.get("records") != count
        or count != 2 * pairs
        or sorted(result["arms"]) != sorted(settings["arms"])
        or result["workflows"] != count * len(settings["arms"])
        or any(
            result.get(k) != settings[k] for k in ("seed", "order", "temperature", "backend", "operator")
        )
    ):
        raise ValueError("Inconsistent editor registration or count")
    for group in result["arms"].values():
        if any(group[key]["n"] != pairs for key in ("with_reply", "without_reply", "hold")):
            raise ValueError("Missing positive or matched control")
    return {"tickets": count, "workflows": result["workflows"]}


def inventory():
    def read(name):
        return json.loads((REPORTS / (name + ".json")).read_text(encoding="utf-8"))

    groups = public_groups()
    counts = {key: len(rows) for key, rows in groups.items()}
    handoff = counts["early_pairs"] + counts["shift"]
    indexed = [
        (text, json.dumps(state, sort_keys=True, allow_nan=False))
        for rows in groups.values()
        for text, state in rows
    ]
    blind = {k: receipt_count(read(path), read("runs/" + k)) for k, path in BLIND.items()}
    blind["editor"] = workflow_count(read("protocol-editor"), read("runs/editor-blind"))
    held_out = sum(s["tickets"] for s in blind.values())
    return {
        "schema": "relay.ticket-inventory.v2",
        "records": len(indexed) + held_out,
        "development": len(indexed) - handoff,
        "handoff": handoff,
        "public": {
            "groups": counts,
            "records": len(indexed),
            "distinct_texts": len({text for text, _ in indexed}),
            "distinct_states": len({state for _, state in indexed}),
            "distinct_inputs": len(set(indexed)),
        },
        "blind": {
            "groups": blind,
            "records": held_out,
            "runs": sum(s.get("runs", 0) for s in blind.values()),
            "workflows": blind["editor"]["workflows"],
        },
    }


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2))
