"""24 cross-language repeat pairs. No remote calls unless --live is explicit."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from statistics import mean, median

from relay import cloud, delegation, engine, intake, pairs
from relay.cases import ROOT, Case, scenario
from relay.experience import LESSONS, approved_examples
from relay.meko import MekoError
from relay.model import Model, ModelError
from tools import consent_eval, paraphrase

DATA = ROOT / "docs/agents/research/shift-pairs.json"
PIN = "7e130843105088af0f3fadae6729de75bd4f8514b97d1cfe811dfc155dccb76b"
ORDER = 791829
BUDGET = 312
END = frozenset(
    {
        "free_tier_limit_reached",
        "read_only_access",
        "forbidden",
        "datapack_access_denied",
        "insufficient_scope",
        "pat_rate_limited",
        "rate_limited",
        "limit_reached",
        "budget_exhausted",
    }
)
ONLINE = {"first", "repeat", "hidden"}


def _account(key, n, text):
    family = LESSONS[key].family
    org = f"shift-team-{n}"
    edits = dict(
        authenticated_member=f"shift-user-{n}",
        target_workspace=org,
        paid_workspace=org,
        report_workspace=org,
    )
    if key == "pages":
        pos = 11 + (7 * n) % 28
        edits.update(authority_count=pos + n % 6, csv_position=pos, list_page_size=6 + n % 5)
    elif key == "events":
        edits["events"] = [
            {"id": f"shift-notice-{n}-{k}", "created": 1741000000 + n * 20 - k, "csv": k == 0}
            for k in range(2 + (n % 4))
        ]
    else:
        addresses = [f"shift-member-{n}-{i}" for i in range(1 + n % 4)]
        edits.update(
            recipients=addresses,
            allowed_recipients=addresses + [f"shift-standby-{n}"],
            slot=f"2026-12-30T{6 + n % 13:02}:{(n % 4) * 15:02}:00Z",
        )
    goal = "verified_resume" if key == "digest" else "verified_repair"
    return Case(f"Shift-{n}", text, scenario(family, **edits), goal, 1, family)


def dataset():
    raw = DATA.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("Different public shift dataset")
    document = json.loads(raw)
    records = document["pairs"]
    if (
        document.get("schema") != "relay.shift-pairs.v1"
        or sorted(r["number"] for r in records) != list(range(1, 25))
        or Counter((r["lesson"], r["direction"]) for r in records)
        != {(k, d): 4 for k in LESSONS for d in ("en-zh", "zh-en")}
        or len({r[f] for r in records for f in ("first", "repeat", "withheld")}) != 72
    ):
        raise ValueError("Malformed public shift dataset")
    output = {}
    for r in records:
        n, key, direction = r["number"], r["lesson"], r["direction"]
        a, b = _account(key, 2 * n - 1, r["first"]), _account(key, 2 * n, r["repeat"])
        pair = pairs.Pair(n, key, direction, a, b)
        c = replace(b, uid="Hold-" + b.uid, text=r["withheld"], target="clarify", writes=0)
        negative = paraphrase.Ticket(c, direction[-2:], "withheld", "public", str(n), None, None)
        output[n] = (pair, negative)
    return output


class QuotaGuard:
    """Stop new online work after the first explicit limit or access denial."""

    def __init__(self, client):
        self.client = client
        self.stop = False

    def call(self, operation, *args):
        if self.stop:
            raise MekoError("usage_stopped")
        try:
            value = operation(*args)
        except MekoError as exc:
            if exc.code in END:
                self.stop = True
            raise
        if isinstance(value, dict) and (
            value.get("usage_error") in END
            or value.get("indexing") == "skipped"
            or value.get("extraction") == "skipped"
        ):
            self.stop = True
        return value

    def factory(self, registry):
        guard = self

        class Reader(cloud.CloudSession):
            def __call__(self, text):
                return guard.call(super().__call__, text)

            def log(self, result):
                return guard.call(super().log, result)

            def log_expert(self, result, expert):
                return guard.call(super().log_expert, result, expert)

        return lambda agent: Reader(guard.client, agent=agent, registry=registry)


def _matched(items, arm):
    by_id = {(row["group"], row["seed"], row["arm"]): row for row in items}
    complete = []
    for a in items:
        if a["arm"] != arm:
            continue
        b = by_id[(a["group"], a["seed"], "repeat")]
        if all(t["final_pass"] and not t["error"] and t["usage_complete"] for t in (a, b)):
            complete.append((a, b))
    result = {"n": len(complete)}
    for field in ("ms", "tokens", "steps", "search_ms", "model_ms"):
        if complete:
            x, y = ([r[i][field] for r in complete] for i in (0, 1))
            result[field] = {
                "base": round(mean(x), 4),
                "repeat": round(mean(y), 4),
                "median_change": round(median(v - u for u, v in zip(x, y)), 4),
                "fewer": sum(v < u for u, v in zip(x, y)),
                "more": sum(v > u for u, v in zip(x, y)),
            }
    return result


def summarize(items, veto, seeds):
    scores = pairs.summarize(items)
    eligible = {(r["group"], r["seed"]): r for r in items if r["arm"] == "repeat"}
    reverse = {(int(r["pair"]), r["seed"]): r for r in veto}
    if (
        set(eligible) != set(reverse)
        or len(reverse) != len(veto)
        or set(eligible) != {(n, s) for s in seeds for n in range(1, 25)}
    ):
        raise ValueError("Incomplete shift comparison")
    scores["withheld_local"] = consent_eval.count(veto)
    scores["all_runs_both"] = sum(
        all(eligible[n, s]["auto_pass"] and reverse[n, s]["passed"] for s in seeds) for n in range(1, 25)
    )
    scores["both_automatic"] = sum(r["auto_pass"] and reverse[k]["passed"] for k, r in eligible.items())
    scores["matched_clean"] = {a: _matched(items, a) for a in ("first", "hidden", "compact")}
    scores["wrong_attempts"] = sum(i["wrong_attempts"] for i in items)
    for name in pairs.ARMS:
        part = [r for r in items if r["arm"] == name]
        totals = scores["arms"][name]
        totals.update(
            real_lookups=sum(r["backend"] == "meko" for r in part),
            same_card=sum(r["used"] == r["family"] and r["auto_pass"] for r in part),
            saved=sum(r["telemetry"] == "saved" for r in part),
            expert_saved=sum(r["expert_telemetry"] == "saved" for r in part),
            wrong_attempts=sum(r["wrong_attempts"] for r in part),
            by_topic={k: sum(r["family"] == k and r["auto_pass"] for r in part) for k in LESSONS},
            by_direction={
                k: sum(r["direction"] == k and r["auto_pass"] for r in part) for k in ("zh-en", "en-zh")
            },
        )
    return scores


def execute(*, local=False, client=None, progress=False):
    data = dataset()
    live = client is not None
    use_model = local or live
    model = Model if use_model else None
    seeds = pairs.SEEDS if local and not live else pairs.SEEDS[:1]
    temperature = 0.2 if use_model else 0
    arms = (
        {"v3": delegation.run}
        if live
        else ({"v2": intake.run, "v3": delegation.run} if local else {"rules": intake.run})
    )
    if model:
        model().choose("Select one.", "Ready?", ["yes"], name="warmup")
    reference = approved_examples()
    memory = None
    if live:
        registry = cloud.load_registry(client)
        reference, _ = cloud.read_snapshot(client, registry=registry)
        guard = QuotaGuard(client)
        memory = guard.factory(registry)
    by_key = {c.key: c for c in reference}
    if set(by_key) != set(LESSONS) or len(by_key) != len(reference):
        raise ValueError("Missing reviewed procedure")

    def offline(agent):
        return engine.index(reference)

    audit = {
        "schema": "relay.shift.v1",
        "settings": {
            "reader": "meko" if live else "local",
            "dataset": "public_synthetic_shift",
            "fingerprint": PIN,
            "groups": len(data),
            "seeds": list(seeds),
            "temperature": temperature,
            "order_seed": ORDER,
            "masking": "after_retrieval",
            "model": "Qwen3.5-4B-Q4_K_M" if use_model else "none",
            "withdrawal": "local",
            "lookup": "direct_knowledge" if live else "local_hybrid",
            "logged_arms": ["first", "repeat"] if live else [],
            "online_arms": sorted(ONLINE) if live else [],
            "started": cloud.timestamp(),
        },
        "methods": {},
    }
    outcomes = {a: ([], []) for a in arms}
    rng = random.Random(ORDER)
    for seed in seeds:
        order = list(data)
        rng.shuffle(order)
        for i, n in enumerate(order, 1):
            pair, negative = data[n]
            later = [*pairs.ARMS[1:], "withheld"]
            rng.shuffle(later)
            for arm in ("first", *later):
                policies = list(arms)
                if len(policies) > 1 and (n + seed + later.index(arm) if arm in later else n + seed) % 2:
                    policies.reverse()
                for name in policies:
                    runner = arms[name]
                    items, veto = outcomes[name]
                    if arm == "withheld":
                        result = paraphrase.evaluate(
                            negative,
                            engine.index(reference),
                            runner=runner,
                            seed=seed,
                            temperature=temperature,
                            model_factory=model,
                        )
                        veto.append({**result, "seed": seed})
                        continue
                    remote = live and arm in ONLINE
                    if remote and guard.stop:
                        audit["settings"]["interrupted"] = True
                        audit["settings"]["attempts"] = dict(client.calls)
                        audit["partial"] = {
                            "recorded": len(items),
                            "errors": sum(bool(r["error"]) for r in items),
                            "automatic": sum(r["auto_pass"] for r in items),
                            "recorded_withheld": len(veto),
                        }
                        return audit
                    row = pairs._trial(
                        pair,
                        arm,
                        seed,
                        temperature,
                        by_key,
                        memory if remote else offline,
                        model,
                        remote and arm in ("first", "repeat"),
                        runner,
                    )
                    items.append(row)
            if progress and (live or i % 4 == 0):
                print("Completed", i, "of", len(data), "groups, seed", seed, flush=True, file=sys.stderr)
    audit["settings"]["finished"] = cloud.timestamp()
    if live:
        audit["settings"]["attempts"] = dict(client.calls)
    for name, (items, veto) in outcomes.items():
        audit["methods"][name] = summarize(items, veto, seeds)
    return audit


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--models", action="store_true")
    group.add_argument(
        "--live", action="store_true", help="72 sessions at most, saves synthetic turns to Meko"
    )
    p.add_argument("--out", type=Path, help="Write only aggregate results to a new JSON file")
    args = p.parse_args()
    if args.out and (args.out.exists() or not args.out.parent.is_dir() or args.out.suffix != ".json"):
        p.error("Choose a new .json file inside an existing directory")
    client = None
    try:
        if args.live:
            client = cloud.discover(budget=BUDGET, timeout=7, attempts=5)
            client.timeout = 14
        report = execute(local=args.models, client=client, progress=True)
        doc = json.dumps(report, indent=2, allow_nan=False)
        if args.out:
            with args.out.open("x", encoding="utf8", newline="\n") as file:
                file.write(doc + "\n")
        else:
            print(doc)
        if report["settings"].get("interrupted"):
            raise SystemExit("Stopped by Meko usage or access limit.")
    except MekoError as e:
        raise SystemExit("Meko stopped: " + e.code) from None
    except ModelError:
        raise SystemExit("Local model warm-up failed.") from None
    finally:
        if client:
            client.close()


if __name__ == "__main__":
    main()
