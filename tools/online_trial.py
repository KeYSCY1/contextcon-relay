"""End-to-end Meko smoke trial with original synthetic tickets. Never reads held-out tests."""

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from relay.cases import load_cases
from relay.cloud import STORE, CloudSession, connect, sync_snapshot, timestamp
from relay.engine import run
from relay.grader import grade
from relay.meko import MekoError
from relay.model import Model, ModelError


def trial(client, cases, folder, *, broad=False):
    results = []
    for c in cases:
        live = CloudSession(client, broad=broad)
        env = c.begin()
        start = time.perf_counter()
        try:
            result = run(env, c.text, live, model=Model(), variant="guarded")
            check = grade(c, env, result)
            try:
                logged = live.log(result)
            except MekoError as err:
                logged = {"error": err.code}
            record = {
                "status": result["status"],
                "hits": result["trace"][1]["detail"]["matches"],
                "used": result["used"],
                "metrics": result["metrics"],
                **check,
                "logging": logged,
                "lookup": result["trace"][1]["detail"]["method"],
            }
            (folder / (c.uid + ".json")).write_text(json.dumps(result, ensure_ascii=False), encoding="utf8")
        except (MekoError, ModelError) as err:
            record = {"error": getattr(err, "code", "model_error"), "passed": False}
        record.update({"ticket": c.uid, "wall_s": round(time.perf_counter() - start, 2)})
        print(json.dumps(record), flush=True)
        results.append(record)
        (folder / "aggregate.json").write_text(json.dumps(results, indent=2))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tickets", nargs="+", default=["P01", "P02", "R01", "D01"])
    parser.add_argument("--sync", action="store_true", help="Refresh the local reviewed snapshot")
    parser.add_argument(
        "--also-context", action="store_true", help="Test broad knowledge bucket before direct retrieval"
    )
    parser.add_argument("--run", action="store_true", help="Use real quotas for at most 8 public test cases")
    args = parser.parse_args()
    if not (args.run or args.sync):
        print("Offline by default. Set --run to use Meko Cloud and the local language model.")
        return
    catalog = {x.uid: x for x in load_cases()}
    if not all(x in catalog for x in args.tickets) or len(args.tickets) > 8:
        parser.error("Only 1–8 public ticket IDs are supported")
    folder = STORE / "live" / uuid.uuid4().hex[:10]
    folder.mkdir(parents=True)
    client = connect(budget=2 + 5 * len(args.tickets), timeout=10)
    try:
        print("Trial", folder.name, timestamp(), flush=True)
        client.tools()
        if args.sync:
            print("Approved records", len(sync_snapshot(client)), flush=True)
        if args.run:
            rows = trial(client, [catalog[k] for k in args.tickets], folder, broad=args.also_context)
            if not all(r["passed"] and r.get("logging", {}).get("saved") for r in rows):
                raise SystemExit(1)
    finally:
        print("Tool attempts", json.dumps(client.calls), flush=True)
        client.close()


if __name__ == "__main__":
    try:
        main()
    except MekoError as e:
        raise SystemExit(f"Cloud trial stopped: {e.code}")
