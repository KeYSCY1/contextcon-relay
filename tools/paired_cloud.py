"""Opt-in paired trials with real Meko retrieval and the local model."""

import argparse
import json
import sys
import uuid
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from relay.cloud import STORE, CloudSession, discover, load_registry, read_snapshot, timestamp
from relay.meko import MekoError
from relay.pairs import experiment


def run(client, *, groups=6, broad=False):
    registry = load_registry(client)
    # The snapshot defines the set of known approved digests for evaluation only.
    # Every procedure supplied to a model must come from the real session below.
    cards, _ = read_snapshot(client, registry=registry)

    def factory(agent):
        return CloudSession(client, agent=agent, registry=registry, broad=broad)

    started = timestamp()
    payload = experiment(cards=cards, search_factory=factory, group_limit=groups, log_search=True)
    payload["settings"].update(
        {
            "reader": "meko",
            "started": started,
            "finished": timestamp(),
            "also_context": broad,
            "attempts": dict(client.calls),
        }
    )
    return payload


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", action="store_true", help="Make 4 metered live lookups per group")
    p.add_argument("--groups", type=int, choices=range(1, 7), default=6)
    p.add_argument("--also-context", action="store_true")
    args = p.parse_args()
    if not args.live:
        print("No network calls. --live uses up to 24 synthetic Meko sessions.")
        return
    ident = uuid.uuid4().hex[:10]
    folder = STORE / "live" / ident
    folder.mkdir(exist_ok=False, parents=True)
    print("Trial", ident, "maximum sessions", args.groups * 4, flush=True)
    client = discover(budget=args.groups * 4 * (6 if args.also_context else 5), attempts=5, timeout=7)
    try:
        data = run(client, groups=args.groups, broad=args.also_context)
        (folder / "pairs.json").write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf8")
        for arm, item in data["summary"]["arms"].items():
            print(
                arm,
                item["auto_pass"],
                "/",
                item["n"],
                "errors",
                item["errors"],
                "mean ms",
                item["mean"]["ms"],
                "tokens",
                item["observed_tokens"],
                "steps",
                item["mean"]["steps"],
            )
        print("Confirmed transfers", data["summary"]["verified_transfers"])
        print("Telemetry", sum(r["telemetry"] == "saved" for r in data["rows"]), "/", args.groups * 4)
        if any(r["error"] for r in data["rows"]):
            raise SystemExit(2)
    finally:
        print("Tools attempted", dict(client.calls))
        client.close()


if __name__ == "__main__":
    try:
        main()
    except MekoError as err:
        raise SystemExit("Cloud trial stopped: " + err.code) from None
