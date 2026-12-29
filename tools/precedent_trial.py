"""Two fresh Meko lookup sessions and a local replay of six public states."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace

from relay import cloud, engine, intake, precedent
from relay.cases import load_cases
from relay.followup import REPLIES
from relay.grader import grade
from relay.meko import MekoError
from relay.world import WRITES

GROUPS = {"export": ("P01", "P02"), "digest": ("R01", "R02")}


def replay(topic, cards):
    cases = {c.uid: c for c in load_cases()}
    positive, blocked = GROUPS[topic]
    yes, no = REPLIES["en"][topic]
    report = {}
    for role, uid, text in (
        ("allowed", positive, yes),
        ("ineligible", blocked, yes),
        ("refused", positive, no),
    ):
        case = replace(cases[uid], text=text)
        env = case.begin()
        result = intake.run(env, text, engine.index(cards))
        attempts = sum(e["action"] in WRITES for e in env.log)
        if role == "refused":
            ok = result["status"] == "clarify" and not (
                attempts or env.mutations or env.export_csv or env.deliveries or env.outbox or result["used"]
            )
        else:
            ok = grade(case, env, result)["passed"]
        report[role] = {
            "passed": ok,
            "attempts": attempts,
            "writes": len(env.mutations),
            "used": result["used"],
        }
    return report


def trial(client, *, verified_only=False):
    results = []
    for topic in GROUPS:
        row = {"topic": topic, "linked": False, "passed": 0}
        try:
            cards, stats = precedent.inspect(client, topic, verified_only=verified_only)
            checks = replay(topic, cards)
            used = checks["allowed"]["used"]
            row.update(
                stats,
                checks=checks,
                linked=bool(used and checks["allowed"]["passed"] and stats["by_fix"].get(used)),
                passed=sum(t["passed"] for t in checks.values()),
            )
        except MekoError as e:
            row["error"] = e.code
        results.append(row)
    return {
        "schema": "relay.history.v1",
        "query": "verified" if verified_only else "topic",
        "synthetic": True,
        "reader": "rules",
        "groups": len(GROUPS),
        "linked": sum(row["linked"] for row in results),
        "replays": 3 * len(GROUPS),
        "passed": sum(row["passed"] for row in results),
        "attempts": dict(client.calls),
        "results": results,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", action="store_true")
    p.add_argument("--verified-only", action="store_true", help="Ask for successful outcomes for each topic")
    args = p.parse_args()
    if not args.live:
        print("No remote calls. Use --live only with a dedicated Relay test datapack.")
        return
    try:
        client = cloud.discover(budget=16, timeout=6, attempts=5)
        try:
            client.timeout = 14
            print(json.dumps(trial(client, verified_only=args.verified_only), indent=2))
        finally:
            client.close()
    except MekoError as e:
        raise SystemExit("Discovery failed: " + e.code) from None


if __name__ == "__main__":
    main()
