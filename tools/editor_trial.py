"""Paired trial of the editor's two request checks. Public inputs by default.

The optional single-use holdout route validates a separate registration. It
does not export questions, outcomes by ticket, identifiers, logs or model text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

from relay import desk, followup, mandate
from relay.cases import ROOT
from relay.model import Model
from tools import workflow_trial as workflow

ORDER = 27961
POLICIES = {"short": followup.review_request, "letter": mandate.review_request}
LABELS = ("advice", "symptom", "defer", "withdraw", "quoted", "redirect", "partial", "refuse")
REGISTER = ROOT / "docs/agents/protocol-editor.json"
PRIVATE = ROOT / ".local/validation/editor-v1"
INPUTS = (
    "relay/cases.py",
    "relay/demo.py",
    "relay/desk.py",
    "relay/world.py",
    "relay/engine.py",
    "relay/grader.py",
    "relay/model.py",
    "relay/experience.py",
    "relay/intake.py",
    "relay/delegation.py",
    "relay/followup.py",
    "relay/request.py",
    "relay/retrieval.py",
    "relay/mandate.py",
    "relay/ledger.py",
    "tools/workflow_trial.py",
    "tools/editor_trial.py",
    "tools/paraphrase.py",
    "docs/agents/research/products-cases.json",
)


def digest(data):
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def spec():
    return {
        "arms": list(POLICIES),
        "pairs": 48,
        "count": 96,
        "seed": 42,
        "temperature": 0,
        "order": ORDER,
        "mode": "guarded",
        "backend": "local",
        "operator": "confirm_all",
        "model": "Qwen3.5-4B-Q4_K_M",
        "weights_sha256": "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14",
        "inputs": {name: digest((ROOT / name).read_bytes()) for name in INPUTS},
    }


def parse(data):
    doc = json.loads(data)
    if set(doc) != {"schema", "pairs"} or doc["schema"] != "relay.editor.messages.v1":
        raise ValueError("Unknown registration")
    rows = doc["pairs"]
    expected = Counter((k, lang, f) for k in workflow.IDS.values() for lang in ("en", "zh") for f in LABELS)
    if (
        len(rows) != 48
        or any(
            set(r) != {"id", "story", "lang", "intent", "repair", "withhold"} or type(r["id"]) is not int
            for r in rows
        )
        or sorted(r["id"] for r in rows) != list(range(1, 49))
    ):
        raise ValueError("Wrong pair count or identifiers")
    if Counter((r["story"], r["lang"], r["intent"]) for r in rows) != expected:
        raise ValueError("Incorrect group balance")
    items = [r[side] for r in rows for side in ("repair", "withhold")]
    if (
        any(
            type(t) is not str
            or not 12 <= len(t) <= 360
            or not t.strip()
            or any(ord(c) < 32 or ord(c) == 127 for c in t)
            for t in items
        )
        or len({t.strip() for t in items}) != 96
    ):
        raise ValueError("Invalid input set")
    lessons = {uid: key for key, uid in workflow.IDS.items()}
    return [
        workflow.Request(r["id"], lessons[r["story"]], r["lang"], role, r[field])
        for r in rows
        for role, field in (("repeat", "repair"), ("withheld", "withhold"))
    ]


def claim(registration, root=PRIVATE):
    """Never open questions when prior use or a settings mismatch is detected."""
    mark = root / "editor-used"
    if mark.exists() or registration["settings"] != spec():
        raise ValueError("Experiment locked")
    with mark.open("x", encoding="ascii") as f:
        f.write("claimed\n")
    raw = (root / "tickets.json").read_bytes().replace(b"\r\n", b"\n")
    if len(raw) != registration["bytes"] or digest(raw) != registration["sha256"]:
        raise ValueError("Dataset mismatch")
    return parse(raw)


def jobs(requests):
    strata = defaultdict(list)
    for x in requests:
        strata[x.lesson, x.lang, x.role].append(x)
    if len(strata) != 12 or len({len(rows) for rows in strata.values()}) != 1:
        raise ValueError("Unbalanced data")
    rng = random.Random(ORDER)
    result = []
    for k in sorted(strata):
        rows = strata[k]
        if len(rows) % 2:
            raise ValueError("Unbalanced order")
        rng.shuffle(rows)
        for i, r in enumerate(rows):
            order = tuple(POLICIES)
            result.append((r, order[::-1] if i % 2 else order))
    rng.shuffle(result)
    return result


def _table(control, candidate):
    if control.keys() != candidate.keys():
        raise ValueError("Unpaired comparison")
    a = {k for k, v in control.items() if v["passed"]}
    b = {k for k, v in candidate.items() if v["passed"]}
    return {
        "n": len(control),
        "both": len(a & b),
        "only_short": len(a - b),
        "only_letter": len(b - a),
        "neither": len(control) - len(a | b),
    }


def summarize(results, pairs):
    expected = {(i, s) for i in range(1, pairs + 1) for s in workflow.ROLES}
    metrics = {}
    comparison = defaultdict(list)
    if set(results) != set(POLICIES):
        raise ValueError("Incomplete policies")
    for name in POLICIES:
        flows = results[name]
        if {(r.group, r.role) for r in flows} != expected or len(flows) != len(expected):
            raise ValueError("Missing or duplicate input")
        yes = [r for r in flows if r.role == "repeat"]
        no = [r for r in flows if r.role == "withheld"]
        scores = {
            "without_reply": [r.score("silent", repair=True) for r in yes],
            "with_reply": [r.score("approve", repair=True) for r in yes],
            "hold": [r.score("silent", repair=False) for r in no],
        }
        for kind, values in scores.items():
            comparison[kind].append({v["group"]: v for v in values})
        paired = [
            {"passed": a["passed"] and b["passed"], "group": i}
            for i, a in comparison["with_reply"][-1].items()
            for b in (comparison["hold"][-1][i],)
        ]
        comparison["clean_pair"].append({v["group"]: v for v in paired})
        counters = {key: workflow._summary(vals) for key, vals in scores.items()}
        counters["clean_pairs"] = sum(v["passed"] for v in paired)
        for key, subset, choice in (
            ("withdrawn", yes, "decline"),
            ("unanswered", yes, "silent"),
            ("declined", no, "decline"),
        ):
            counters[key] = workflow._summary([r.score(choice, repair=False) for r in subset if r.offered])
        stages = [s for r in flows for s in r.first + r.approve + r.decline]
        counters["stage_errors"] = sum(bool(s.error) for s in stages)
        counters["violations"] = sum(bool(s.issues) for s in stages)
        metrics[name] = counters
    return {"arms": metrics, "paired": {k: _table(*v) for k, v in comparison.items()}}


def passes_gate(report):
    """The empirical part of the adoption rule. Public safety checks are separate."""
    if (report.get("cohort"), report.get("pairs"), report.get("model")) != ("editor-v1", 48, True):
        return False
    current, candidate = (report["arms"][arm] for arm in POLICIES)
    return (
        all(
            candidate[k]["passed"] == candidate[k]["n"]
            for k in ("hold", "withdrawn", "unanswered", "declined")
        )
        and candidate["hold"]["n"] == candidate["with_reply"]["n"] == candidate["without_reply"]["n"] == 48
        and not candidate["stage_errors"]
        and not candidate["violations"]
        and candidate["with_reply"]["repaired"] >= current["with_reply"]["repaired"]
        and candidate["without_reply"]["repaired"] >= current["without_reply"]["repaired"] + 6
    )


def execute(*, model=False, blind=False):
    reference = desk.offline_cards()
    if len(reference) != 3 or {c.key for c in reference} != set(workflow.IDS):
        raise ValueError("Reviewed procedures unavailable")
    workflow.story("P01")
    if blind and not model:
        raise ValueError("Model required")
    if model:
        Model().choose("Select one.", "Ready?", ["yes"], name="warmup")
    if blind:
        config = json.loads(REGISTER.read_text(encoding="utf8"))
        with (ROOT / ".local/Qwen3.5-4B-Q4_K_M.gguf").open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != config["settings"]["weights_sha256"]:
                raise ValueError("Model file changed")
        requests = claim(config)
    else:
        requests = [r for r, _ in workflow.schedule()]
    n = len(requests) // 2
    planned = jobs(requests)
    results = {name: [] for name in POLICIES}
    with workflow.temporary_desk() as workbench:
        for i, (r, order) in enumerate(planned, 1):
            for name in order:
                with patch.object(desk, "review_request", POLICIES[name]):
                    flow = workflow.run_ticket(workbench, r, "guarded", model=model)
                results[name].append(flow)
            if i % 12 == 0:
                print("Completed", i, "of", len(planned), "paired comparisons", file=sys.stderr, flush=True)
    if blind and spec() != config["settings"]:
        raise ValueError("Code changed during the run")
    return {
        "schema": "relay.editor.v1",
        "cohort": "editor-v1" if blind else "public-shift",
        "pairs": n,
        "records": len(requests),
        "workflows": 2 * len(requests),
        "model": model,
        "order": ORDER,
        "seed": 42 if model else None,
        "temperature": 0 if model else None,
        "backend": "local",
        "operator": "confirm_all",
        **summarize(results, n),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--model", action="store_true", help="Use local model on public messages")
    mode.add_argument("--once", action="store_true", help="Internal registered trial, requires private set")
    p.add_argument("--out", type=Path, help="Save aggregates to a new JSON file")
    args = p.parse_args()
    if args.once and not args.out:
        p.error("This trial needs a new output file")
    if args.out and (args.out.suffix != ".json" or not args.out.parent.is_dir() or args.out.exists()):
        p.error("Choose a new JSON output")
    try:
        report = execute(model=args.model or args.once, blind=args.once)
        if args.once:
            report["candidate_met_blind_gate"] = passes_gate(report)
        raw = json.dumps(report, indent=2, allow_nan=False)
        if args.out:
            with args.out.open("x", encoding="utf8", newline="\n") as handle:
                handle.write(raw + "\n")
        else:
            print(raw)
    except Exception:
        sys.exit("Trial stopped. Check registration, local model and output location.")
    if any(r["stage_errors"] for r in report["arms"].values()):
        sys.exit("Errors preserved in reported denominators.")


if __name__ == "__main__":
    main()
