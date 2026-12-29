"""Confirm a previously reviewed version across languages with two fresh Meko agents.

No cloud call occurs without --live. Only anonymous aggregates are written.
This is an integration test with a scripted demonstration. It never promotes,
deletes, or changes a reviewed memory or a stored release artifact.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from time import sleep

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from relay.cloud import discover, timestamp
from relay.meko import MekoError
from relay.model import ModelError
from relay.transfer import perform_transfer
from relay.workshop import handoff

FLOWS = {
    "pages": ["account", "ledger", "resync", "verify"],
    "events": ["account", "ledger", "resync", "verify"],
    "digest": ["account", "schedule", "resume", "verify"],
}


def evaluate(client, *, model=False, groups=6):
    stats = Counter()
    errors = Counter()
    methods = Counter()
    started = timestamp()
    pending = []
    cases = [(k, lang) for k in FLOWS for lang in ("zh", "en")][:groups]
    for name, lang in cases:
        body = {"id": name, "lang": lang, "steps": FLOWS[name]}
        try:
            proposal = handoff(body)["card"]

            def verify(case, alternate, opposite, digest):
                return perform_transfer(
                    client, case, alternate, opposite, digest, use_model=model, pending=pending
                )

            transfer = handoff({**body, "approve": proposal["digest"]}, on_review=verify)["transfer"]
            proof = transfer["proof"]
            stats["completed"] += 1
            stats["artifact_matches"] += int(bool(proof["verified"]))
            for metric in ("fetched", "control_fetched", "selected", "protected", "recovered"):
                stats[metric] += int(proof[metric])
            stats["masked_repaired"] += int(transfer["omitted"]["passed"])
            stats["masked_handoffs"] += int(transfer["omitted"]["status"] == "escalate")
            stats["control_writes"] += transfer["lookalike"]["writes"]
            for role in ("enabled", "lookalike", "omitted"):
                item = transfer[role]
                stats["wrong_attempts"] += item["wrong_attempts"]
                stats["total_tokens"] += item["metrics"]["input"] + item["metrics"]["output"]
                if role == "omitted":
                    continue
                logging = item["logging"]
                stats["messages_saved"] += int(logging["saved"])
                stats["exact_readbacks"] += int(logging["readback"])
                stats["usage_confirmed"] += int(logging.get("usage_recorded", False))
                stats["quota_skip_signals"] += sum(
                    logging.get(k) == "skipped" for k in ("indexing", "extraction")
                )
                stats["logging_errors"] += int("error" in logging or "usage_error" in logging)
                stats["readback_rechecks"] += int(logging.get("reads", 0) > 1)
                stats["read_errors"] += int("read_error" in logging)
                metadata = next(row["detail"] for row in item["trace"] if row["action"] == "search")
                methods[metadata["method"]] += 1
        except MekoError as err:
            errors[err.code] += 1
        except ModelError:
            errors["model_error"] += 1
        except Exception:
            errors["engine_error"] += 1
        print("Completed attempts", stats["completed"] + sum(errors.values()), "/", groups, flush=True)
    stats["delayed_attempts"] = len(pending)
    if pending:
        print("Checking unconfirmed sessions once more, read-only.", flush=True)
        sleep(25)
        for log, read in pending:
            read()
            stats["delayed_matches"] += int(log["readback"])
    stats["final_matches"] = stats["exact_readbacks"] + stats["delayed_matches"]
    return {
        "schema": "relay.cloud-workshop.v2",
        "settings": {
            "groups": len(cases),
            "controls": len(cases),
            "readback": "exact_session_at_most_twice_plus_one_delayed_read_after_25s",
            "messages_expected": len(cases) * 2,
            "model": "Qwen3.5-4B-Q4_K_M" if model else "none",
            "intake": "grounded-v2",
            "rehearsal": "scripted_reconstruction_of_reviewed_versions",
            "retrieval": "Meko Cloud",
            "started": started,
            "finished": timestamp(),
        },
        "summary": dict(stats),
        "methods": dict(methods),
        "attempts": dict(client.calls),
        "errors": dict(errors),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", action="store_true")
    p.add_argument("--model", action="store_true")
    p.add_argument("--groups", type=int, choices=range(1, 7), default=6)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if not args.live:
        print("Dry run. Use --live for up to", 18 * args.groups, "metered tool calls.")
        return
    if args.out and args.out.exists():
        p.error("Use a new output file")
    client = discover(budget=18 * args.groups, timeout=12, attempts=5)
    try:
        report = evaluate(client, model=args.model, groups=args.groups)
    finally:
        client.close()
    raw = json.dumps(report, indent=2, allow_nan=False)
    print(raw)
    if args.out:
        with args.out.open("x", encoding="utf-8") as file:
            file.write(raw + "\n")
    summary = report["summary"]
    if (
        report["errors"]
        or any(summary.get(k, 0) != args.groups for k in ("recovered", "protected", "control_fetched"))
        or summary.get("wrong_attempts")
        or summary.get("final_matches") != 2 * args.groups
        or summary.get("logging_errors")
        or (args.model and summary.get("usage_confirmed") != 2 * args.groups)
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    try:
        main()
    except MekoError as err:
        raise SystemExit("Discovery stopped: " + err.code) from None
