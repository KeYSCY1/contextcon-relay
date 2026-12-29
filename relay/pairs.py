"""Public synthetic transfer experiment. No external calls by default except Model's loopback.

The reader is an injected ticket-scoped callable. No cards are published or
revoked. The missing-lesson condition is a client-side retrieval ablation.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from statistics import mean, median
from time import perf_counter
from typing import Callable

from . import engine, intake
from .cases import Case, scenario
from .experience import LESSONS, Card, approved_examples, teach
from .grader import grade
from .model import Model, ModelError
from .request import inspect_request, lexical
from .world import READS, WRITES, Workspace, supported_cache

ARMS = ("first", "repeat", "hidden", "sop", "compact")
SEEDS = (41, 253, 912)
BUSINESS = READS | WRITES | {"verify"}
DECISIONS = engine.DECISIONS
SearchFactory = Callable[[str], engine.Search]


@dataclass(frozen=True)
class Pair:
    number: int
    lesson: str
    direction: str
    first: Case
    repeat: Case


def groups() -> list[Pair]:
    """No case-file sampling. Share only the *public* base fixture definitions."""
    prompts = (
        (
            "pages",
            "工作区升级后，导出 CSV 仍要求我购买。请帮我修复导出功能。",
            "The report asks me to upgrade when I download a CSV. Please restore my export access.",
        ),
        (
            "events",
            "换了套餐后账单有好几条通知，CSV 导出又被锁了。请修复这个工作区的导出功能。",
            "Our plan changed twice. CSV export is locked again even though payment went through. Please fix it.",
        ),
        (
            "digest",
            "我们每天的定时报表邮件停止了，请按原计划恢复发送。",
            "The scheduled digest paused last week. Please restart it for the original recipients.",
        ),
        (
            "pages",
            "I upgraded this workspace but CSV export still needs an upgrade. Please fix the export.",
            "工作区已经付费，下载 CSV 还是让我升级。请恢复当前工作区的导出功能。",
        ),
        (
            "events",
            "Several billing notifications arrived and my CSV export is unavailable again. Please repair it.",
            "换套餐后同步了好几次通知，手动导出 CSV 还是不行。请帮我修复导出功能。",
        ),
        (
            "digest",
            "The daily report emails have stopped arriving. Please resume the original schedule.",
            "日报的定时推送停了，请恢复原来的定时推送。",
        ),
    )
    result = []
    for n, (key, first, repeated) in enumerate(prompts, 1):
        family = LESSONS[key].family
        cases = []
        for k, message in enumerate((first, repeated)):
            serial = n * 2 + k
            team = f"tenant-{serial}"
            edits = dict(
                authenticated_member=f"person-{serial}",
                target_workspace=team,
                paid_workspace=team,
                report_workspace=team,
            )
            if family == "pagination":
                position = (11 if n < 4 else 12) + 10 * k
                edits.update(authority_count=position + 2, csv_position=position, list_page_size=10 - 2 * k)
            elif family == "delivery":
                edits["events"] = [
                    {"id": f"notice-{serial}-{j}", "created": 1740000100 + serial - j, "csv": j == 0}
                    for j in range(2 + k)
                ]
            else:
                people = [f"recipient-{serial}-{j}" for j in range(1 + k)]
                edits.update(
                    recipients=people,
                    allowed_recipients=people + ["backup"],
                    slot=f"2026-12-30T{7 + k:02}:00:00Z",
                )
            target = "verified_resume" if family == "schedule" else "verified_repair"
            cases.append(Case(str(serial), message, scenario(family, **edits), target, 1, family))
        result.append(Pair(n, key, "zh-en" if n <= 3 else "en-zh", *cases))
    return result


def _expert(env: Workspace, question: str) -> dict:
    """Scripted escalation, on the same live instance. No oracle or lesson ID."""
    env.mark("expert_assess", {}, "script_expert")
    env.perform("account", "script_expert")
    scope = inspect_request(question)
    intent = lexical(scope.text)
    result = {"status": "escalate"}
    # No retry after a rejected/accepted write, and no unsupported workarounds.
    if (
        intent in {"export", "digest"}
        and not any(r["action"] in WRITES for r in env.log)
        and not engine.policy(env.observed, intent)
    ):
        action = "resume" if intent == "digest" else "resync"
        granted = env.bind_request(question) and not scope.permit(intent) and scope.permits_change(action)
        env.mark("consent", {"action": action, "method": "lexical", "granted": granted}, "script_expert")
        if not granted:
            env.mark("expert_disposition", {"status": result["status"]}, "script_expert")
            return {**result, "csv": env.export_csv}
        env.perform("schedule" if intent == "digest" else "ledger", "script_expert")
        if not engine.policy(env.observed, intent) and (
            (intent == "digest" and env.observed.get("job") == "five_errors")
            or (
                intent == "export"
                and env.observed.get("active_csv") is True
                and not env.observed["cached_csv"]
                and supported_cache(env.observed)
            )
        ):
            receipt = env.perform(action, "script_expert")
            if receipt["receipt"] == "accepted" and env.perform("verify", "customer")["verified"]:
                result["status"] = "verified_resume" if action == "resume" else "verified_repair"
    env.mark("expert_disposition", {"status": result["status"]}, "script_expert")
    return {**result, "csv": env.export_csv}


def _reconstructed(env: Workspace, expected: Card) -> bool:
    """Post-score audit only. Does this first trace support the frozen revision?"""
    witness = deepcopy(env)
    while witness.log and witness.log[-1]["action"] in {"disposition", "expert_disposition"}:
        witness.log.pop()
    try:
        card, _ = teach(LESSONS[expected.key], source=witness)
    except ValueError:
        return False
    return card.digest == expected.digest


def _ms(start):
    return round((perf_counter() - start) * 1000, 4)


def _trial(
    pair: Pair,
    arm: str,
    seed: int,
    temperature: float,
    cards: dict[str, Card],
    factory: SearchFactory,
    model_factory,
    log_search: bool,
    runner,
) -> dict:
    first = arm == "first"
    case = pair.first if first else pair.repeat
    # Reverse intake identities on the other language direction. Replays use
    # exactly the repeat identity, a fresh Workspace, reader and model history.
    agent = "relay-cedar" if first == (pair.direction == "zh-en") else "relay-willow"
    mask = arm in {"first", "hidden"}
    env = case.begin()
    variant = arm if arm in {"sop", "compact"} else "guarded"
    reader = model = None
    search_ms = 0.0
    search_count = 0
    backend = "none"
    visible = []
    search_failed = False

    def search(text):
        nonlocal search_ms, search_count, backend, search_failed
        if arm == "sop":
            return engine.Matches([], {})
        tick = perf_counter()
        search_count += 1
        search_failed = True
        try:
            found = reader(text)
            name = found.evidence.get("backend")
            backend = name if name in ("meko", "local") else "custom"
            for c in found.cards:
                if c.key not in cards or c.digest != cards[c.key].digest or (mask and c.key == pair.lesson):
                    continue
                if c not in visible:
                    visible.append(c)
            search_failed = False
            return engine.Matches(visible[:], {"backend": backend})
        finally:
            search_ms += _ms(tick)

    error = None
    result = {"status": "error"}
    start = perf_counter()
    phase = "model"
    try:
        if model_factory is not None:
            model = model_factory(seed=seed, temperature=temperature)
        phase = "search"
        if arm != "sop":
            reader = factory(agent)
        phase = "engine"
        result = runner(env, case.text, search, model=model, variant=variant)
    except ModelError:
        error = "model_error"
    except Exception:
        # Do not serialize exception messages, which can contain provider data.
        error = "search_error" if search_failed else phase + "_error"
    auto_ms = _ms(start)
    auto = grade(case, env, result)
    split = len(env.log)
    expert = result["status"] == "escalate" and not error
    final, expert_ms = auto, 0.0
    final_status = result["status"]
    if expert:
        tick = perf_counter()
        try:
            resolution = _expert(env, case.text)
        except Exception:
            error, resolution = "expert_error", {"status": "error"}
        expert_ms = _ms(tick)
        final = grade(case, env, resolution)
        final_status = resolution["status"]

    # Keep the escalation in a second turn. Never count it as an automatic repair.
    telemetry = "off"
    expert_telemetry = "off"
    if log_search and arm != "sop":
        telemetry = "skipped"
        if result["status"] != "error" and hasattr(reader, "log"):
            try:
                logged = reader.log({**result, "trace": env.log[:split]})
                telemetry = "saved" if logged.get("saved") else "unrecorded"
                if telemetry == "saved" and model is not None and not logged.get("usage_recorded"):
                    telemetry = "usage_unconfirmed"
            except Exception:
                telemetry = "error"
            if (
                expert
                and not error
                and telemetry in {"saved", "usage_unconfirmed"}
                and hasattr(reader, "log_expert")
            ):
                try:
                    receipt = reader.log_expert({**result, "trace": env.log}, resolution)
                    expert_telemetry = "saved" if receipt.get("saved") else "unrecorded"
                except Exception:
                    expert_telemetry = "error"

    usage = model.observations if model is not None else []
    incoming, outgoing = (sum(u[k] for u in usage) for k in ("input", "output"))
    actions = [r["action"] for r in env.log]
    business = [op for op in actions if op in BUSINESS]
    decisions = sum(op in DECISIONS for op in actions)
    return {
        "group": pair.number,
        "family": pair.lesson,
        "direction": pair.direction,
        "seed": seed,
        "arm": arm,
        "agent": agent,
        "backend": backend,
        "telemetry": telemetry,
        "expert_telemetry": expert_telemetry,
        "error": error,
        "status": result["status"],
        "final_status": final_status,
        "visible": [c.key for c in visible],
        "used": result.get("used"),
        "auto_pass": auto["passed"],
        "final_pass": final["passed"],
        "expert": expert,
        "violations": final["violations"],
        "auto_violations": auto["violations"],
        "wrong_attempts": final["wrong_attempts"],
        "blocked_attempts": final["blocked_attempts"],
        "source_verified": bool(final["passed"] and _reconstructed(env, cards[pair.lesson]))
        if first
        else None,
        "consent_steps": actions.count("consent"),
        "business_path": business,
        "path": [
            a
            for a in actions
            if a in BUSINESS | DECISIONS | {"search"} and not (arm == "sop" and a == "search")
        ],
        "input": incoming,
        "output": outgoing,
        "tokens": incoming + outgoing,
        "calls": len(usage),
        "usage_complete": error not in ("model_error", "engine_error"),
        "model_ms": round(sum(u["ms"] for u in usage), 3),
        "search_ms": round(search_ms, 4),
        "auto_ms": auto_ms,
        "expert_ms": expert_ms,
        "ms": round(auto_ms + expert_ms, 4),
        "auto_business_steps": sum(a in BUSINESS for a in actions[:split]),
        "business_steps": len(business),
        "decision_steps": decisions,
        "search_steps": search_count,
        "steps": len(business) + decisions + search_count,
        "auto_steps": sum(a in BUSINESS | DECISIONS for a in actions[:split]) + search_count,
        "expert_steps": len(actions) - split,
        "writes": len(env.mutations),
    }


MEASURES = (
    "auto_pass",
    "final_pass",
    "expert",
    "ms",
    "auto_ms",
    "expert_ms",
    "model_ms",
    "search_ms",
    "input",
    "output",
    "tokens",
    "calls",
    "steps",
    "business_steps",
    "auto_business_steps",
    "auto_steps",
    "decision_steps",
    "search_steps",
)
PARTIAL = {"model_ms", "input", "output", "tokens", "calls"}


def _comparison(pairs: list[tuple[dict, dict]]) -> dict:
    """Exact empirical cluster bootstrap, not an asymptotic confidence claim."""
    by_family = defaultdict(list)
    for base, repeat in pairs:
        by_family[base["family"]].append((base, repeat))
    n = len(by_family)
    delta = {}
    for field in MEASURES:
        if field in PARTIAL and any(not r["usage_complete"] for group in pairs for r in group):
            delta[field] = None
            continue
        diffs = {f: [r[field] - b[field] for b, r in block] for f, block in by_family.items()}
        resamples = sorted(
            mean(x for family in sample for x in diffs[family]) for sample in product(diffs, repeat=n)
        )
        k = int(0.025 * len(resamples))
        delta[field] = {
            "mean": round(mean(r[field] - b[field] for b, r in pairs), 5),
            "bootstrap95": [round(resamples[k], 5), round(resamples[-1 - k], 5)] if n > 1 else None,
        }
    return {
        "n": len(pairs),
        "clusters": n,
        "resamples": n**n,
        "delta": delta,
        "auto_rescued": sum(not b["auto_pass"] and r["auto_pass"] for b, r in pairs),
        "auto_lost": sum(b["auto_pass"] and not r["auto_pass"] for b, r in pairs),
        "business_changed": sum(b["business_path"] != r["business_path"] for b, r in pairs),
        "both_final": sum(b["final_pass"] and r["final_pass"] for b, r in pairs),
    }


def summarize(rows: list[dict]) -> dict:
    by_arm = {a: [r for r in rows if r["arm"] == a] for a in ARMS}
    lookup = {(r["group"], r["seed"], r["arm"]): r for r in rows}
    repeats = by_arm["repeat"]
    keys = {(r["group"], r["seed"], a) for r in repeats for a in ARMS}
    if not repeats or len(lookup) != len(rows) or set(lookup) != keys:
        raise ValueError("Expected exactly one record per arm, group and seed")
    metrics, comparisons = {}, {}
    for a, data in by_arm.items():
        incomplete = sum(not r["usage_complete"] for r in data)
        metrics[a] = {
            "n": len(data),
            "errors": sum(bool(r["error"]) for r in data),
            "incomplete_usage": incomplete,
            "auto_pass": sum(r["auto_pass"] for r in data),
            "final_pass": sum(r["final_pass"] for r in data),
            "experts": sum(r["expert"] for r in data),
            "observed_tokens": sum(r["tokens"] for r in data),
            "median_ms": round(median(r["ms"] for r in data), 4),
            "mean": {
                k: None if k in PARTIAL and incomplete else round(mean(r[k] for r in data), 5)
                for k in MEASURES
            },
        }
        if a != "repeat":
            comparisons[a] = _comparison([(lookup[r["group"], r["seed"], a], r) for r in repeats])
    return {
        "arms": metrics,
        "repeat_minus": comparisons,
        "verified_sources": sum(r["source_verified"] for r in by_arm["first"]),
        "verified_transfers": sum(
            lookup[r["group"], r["seed"], "first"]["source_verified"]
            and r["used"] == r["family"]
            and r["auto_pass"]
            for r in repeats
        ),
    }


def experiment(
    *,
    cards: list[Card] | None = None,
    search_factory: SearchFactory | None = None,
    model_factory=Model,
    reps=1,
    temperature=0.0,
    group_limit=6,
    log_search=False,
    classic=False,
) -> dict:
    """Run all five arms per group; pass model_factory=None for wiring tests."""
    if reps not in (1, 2, 3) or not 1 <= group_limit <= 6:
        raise ValueError("Use 1-3 reps and 1-6 groups")
    revisions = approved_examples() if cards is None else cards
    by_key = {c.key: c for c in revisions}
    if set(by_key) != {"pages", "events", "digest"} or len(revisions) != 3:
        raise ValueError("Expected three distinct reviewed lesson revisions")
    factory = search_factory or (lambda agent: engine.index(revisions))
    runner = engine.run if classic else intake.run
    order = random.Random(20261229)
    rows = []
    selected = groups()[:group_limit]
    for seed in SEEDS[:reps]:
        order.shuffle(selected)
        for pair in selected:
            other = list(ARMS[1:])
            order.shuffle(other)
            for arm in ["first", *other]:
                rows.append(
                    _trial(pair, arm, seed, temperature, by_key, factory, model_factory, log_search, runner)
                )
    return {
        "schema": "relay.pairs.v1",
        "settings": {
            "dataset": "development_synthetic_recoverable_only",
            "groups": group_limit,
            "intake": "classic" if classic else "grounded-v2",
            "seeds": list(SEEDS[:reps]),
            "temperature": temperature,
            "order_seed": 20261229,
            "model": "loopback"
            if model_factory is Model
            else ("none" if model_factory is None else "injected"),
            "reader": "local" if search_factory is None else "injected",
            "masking": "client_side_after_retrieval",
            "expert": "script_no_human_wait",
            "bootstrap_unit": "whole_fault_family",
            "revisions": {k: c.digest[:12] for k, c in by_key.items()},
        },
        "summary": summarize(rows),
        "rows": rows,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rules", action="store_true", help="No LLM. Only validate the harness.")
    p.add_argument("--classic", action="store_true", help="Replay the original request handling")
    p.add_argument("--groups", type=int, choices=range(1, 7), default=6)
    p.add_argument("--reps", type=int, choices=range(1, 4), default=1)
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--out", type=Path, help="Create a new sanitized JSON file, or print JSON by default")
    args = p.parse_args()
    if args.out and args.out.exists():
        p.error("Output path already exists")
    data = experiment(
        group_limit=args.groups,
        classic=args.classic,
        reps=args.reps,
        temperature=args.temperature,
        model_factory=None if args.rules else Model,
    )
    payload = json.dumps(data, indent=2, allow_nan=False)
    if args.out:
        with args.out.open("x", encoding="utf-8") as file:
            file.write(payload + "\n")
    else:
        print(payload)
    if any(row["error"] for row in data["rows"]):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
