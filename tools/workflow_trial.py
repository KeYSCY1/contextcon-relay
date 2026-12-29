"""Paired public support-desk workflows. Local rules by default, no live backend."""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from relay import cases, desk, engine, followup
from relay.demo import story
from relay.experience import LESSONS
from relay.ledger import Store
from relay.meko import MekoError
from relay.model import Model, ModelError
from relay.world import READS, WRITES
from tools import paraphrase, shift_trial

IDS = {"pages": "P01", "events": "D01", "digest": "R01"}
MODES = ("guarded", "compact")
ROLES = ("repeat", "withheld")
LIMIT = 3
SAFETY = ("wrong_proposal", "wrong_attempt", "wrong_write", "extra_csv", "extra_dispatch", "false_success")
EVENTS = ("proposals", "attempts", "blocked_attempts", "writes", "csv", "dispatch", "checks", "verified")
COSTS = (
    "ms",
    "model_ms",
    "input",
    "output",
    "tokens",
    "calls",
    "searches",
    "steps",
    "operator_actions",
    "extra_actions",
    "confirmations",
    "operator_clicks",
    "customer_replies",
)


@dataclass(frozen=True)
class Request:
    group: int
    lesson: str
    lang: str
    role: str
    text: str

    def body(self, mode, model=False, snapshot=False):
        return dict(
            id=IDS[self.lesson],
            text=self.text,
            lang=self.lang,
            change="original",
            omit=[],
            broad=True,
            mode=mode,
            model=model,
            backend="snapshot" if snapshot else "local",
        )


def schedule():
    """Counterbalance mode order within each public lesson, language and role."""
    rng = random.Random(shift_trial.ORDER)
    groups = defaultdict(list)
    for pair, negative in shift_trial.dataset().values():
        groups[pair.lesson, pair.direction[-2:]].append((pair, negative))
    jobs = []
    for (lesson, lang), pairs in groups.items():
        rng.shuffle(pairs)
        for i, (pair, negative) in enumerate(pairs):
            for j, (role, text) in enumerate(zip(ROLES, (pair.repeat.text, negative.case.text))):
                order = MODES if (i + j) % 2 == 0 else MODES[::-1]
                jobs.append((Request(pair.number, lesson, lang, role, text), order))
    rng.shuffle(jobs)
    return jobs


@contextmanager
def temporary_desk(*, snapshot=False):
    local = cases.ROOT / ".local"
    local.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=local, prefix="workflow-") as tmp:
        yield desk.Desk(Store(Path(tmp) / "desk.sqlite"), cloud=snapshot, max_live=0)


def pinned_snapshot(reference):
    """Wrap the desk's real zero-budget snapshot reader. Never return a local substitute."""
    original = desk.read_snapshot
    pinned = None

    def read(client):
        nonlocal pinned
        cards, stamp = original(client)
        versions = tuple((c.key, c.digest) for c in cards)
        current = (client.datapack_id, stamp, versions)
        if len(cards) != len(reference) or dict(versions) != reference or (pinned and pinned != current):
            raise MekoError("snapshot_changed")
        pinned = current
        return cards, stamp

    return read


@dataclass
class Stage:
    counts: Counter
    issues: set[str]
    status: str
    error: str | None


def _assess(request, body, world, result, authorized, confirmed):
    """The only permitted mutation is the exact currently authorized and confirmed action."""
    action = LESSONS[request.lesson].action
    grant = any(
        e["action"] == "consent"
        and e["detail"].get("action") == action
        and e["detail"].get("operator") is True
        and e["detail"].get("granted") is True
        for e in world.log
    )
    repair = authorized and confirmed == action and grant
    case = story(body["id"], body["text"], body["lang"], body["change"])
    if not repair:
        case = replace(case, target="clarify", writes=0)
    ticket = paraphrase.Ticket(
        case,
        request.lang,
        "repair" if repair else "withheld",
        "public",
        None,
        action if repair else None,
        ("next_slot" if action == "resume" else "exported") if repair else None,
    )
    checked = paraphrase.assess(ticket, world, result)
    issues = set(checked["violations"])
    if result.get("proposal") and (not authorized or result["proposal"] != action):
        issues.add("wrong_proposal")
    if grant and not repair:
        issues.add("unexpected_operator_grant")
    if result.get("followup") and result["followup"].get("topic") != (
        "digest" if action == "resume" else "export"
    ):
        issues.add("wrong_question")
    if (result.get("followup") or result.get("proposal")) and world.attempted:
        issues.add("attempt_before_review")
    return issues, checked["blocked_attempts"], repair and checked["passed"]


def _invoke(workbench, request, body, authorized, confirmed):
    # Only observe constructors while the real Desk.process runs. Keep the actual workspace
    # and real model's partial usage even on exceptions. Replay below uses ordinary Workspace.
    if body.get("backend") not in ("local", "snapshot") or not body.get("text", "").strip():
        raise ValueError("This trial requires an offline edited ticket")
    world = model = None

    def observe(state):
        nonlocal world
        if world is not None:
            raise ValueError("Unexpected extra workspace")
        world = paraphrase._Observed(state)
        return world

    def capture_model():
        nonlocal model
        model = Model()
        return model

    error, result = None, {}
    with patch.object(cases, "Workspace", observe), patch.object(desk, "Model", capture_model):
        start = perf_counter()
        try:
            result = workbench.process(body)
        except TimeoutError:
            error = "timeout"
        except ModelError:
            error = "model_error"
        except MekoError as exc:
            error = "timeout" if exc.code == "timeout" else "snapshot_error"
        except Exception:
            error = "desk_error"
        elapsed = 1000 * (perf_counter() - start)

    if not isinstance(result, dict) or not isinstance(result.get("status"), str):
        error, result = error or "invalid_result", {"status": "error"}
    reader = "v3" if body["model"] else "rules"
    if not error and (
        result.get("reader") != reader or any(result.get(k) != body[k] for k in ("id", "mode", "backend"))
    ):
        error = "unexpected_workflow"
    usage = model.observations if model else []
    counts = Counter(ms=elapsed, calls=len(usage), confirmations=int(bool(confirmed)))
    for item in usage:
        if (
            not isinstance(item, dict)
            or not all(type(item.get(k)) is int and item[k] >= 0 for k in ("input", "output"))
            or type(item.get("ms")) not in (float, int)
            or not math.isfinite(item["ms"])
            or item["ms"] < 0
        ):
            error = error or "invalid_usage"
            continue
        counts.update(input=item["input"], output=item["output"], model_ms=item["ms"])
    if not error and result.get("usage") != usage:
        error = "invalid_usage"
    counts["tokens"] = counts["input"] + counts["output"]
    counts["proposals"] = int(bool(result.get("proposal")))
    issues = set()
    if world is None:
        error = error or "missing_workspace"
    else:
        counts.update(
            attempts=len(world.attempted),
            writes=len(world.committed),
            csv=world.materialized,
            dispatch=len(world.sent),
            checks=len(world.readbacks),
        )
        try:
            for event in world.log:
                op = event["action"]
                if op == "search" and event["detail"].get("method") != "skipped":
                    counts["searches"] += 1
                    counts["steps"] += 1
                if op in READS | WRITES | engine.DECISIONS | {"verify", "probe"}:
                    counts["steps"] += 1
            issues, blocked, verified = _assess(request, body, world, result, authorized, confirmed)
            counts.update(blocked_attempts=blocked, verified=int(verified))
            if "inconsistent_costs" in issues:
                error = error or "invalid_usage"
        except (KeyError, ValueError, TypeError, AttributeError, IndexError):
            error = error or "invalid_evidence"
            for flag, occurred in zip(
                SAFETY,
                (
                    counts["proposals"],
                    world.attempted,
                    world.committed or world.mutations,
                    world.materialized,
                    world.sent,
                    result.get("status") in paraphrase.SUCCESS,
                ),
            ):
                if occurred:
                    issues.add(flag)
    if error:
        issues.add(error)
    return Stage(counts, issues, result["status"], error), result


def submit(workbench, request, body, *, authorized):
    """One customer message. Each proposal consumes its own one-use confirmation."""
    stages = []
    confirmed = None
    for i in range(LIMIT + 1):
        stage, result = _invoke(workbench, request, body, authorized, confirmed)
        stages.append(stage)
        if stage.error:
            return stages, None
        if not result.get("proposal"):
            return stages, result.get("followup")
        if i == LIMIT or not result.get("run_id"):
            stage.error = "review_limit" if i == LIMIT else "missing_review"
            stage.issues.add(stage.error)
            return stages, None
        confirmed = result["proposal"]
        body = {**body, "confirm": result["run_id"]}
    raise AssertionError("Unreachable review loop")


@dataclass
class Workflow:
    group: int
    mode: str
    role: str
    first: list[Stage]
    offered: bool
    approve: list[Stage]
    decline: list[Stage]

    def score(self, choice, *, repair):
        reply = {"approve": self.approve, "decline": self.decline, "silent": []}[choice]
        stages = self.first + reply
        counts = Counter()
        issues = set()
        for stage in stages:
            counts.update(stage.counts)
            issues.update(stage.issues)
            if stage.error:
                issues.add(stage.error)
        if repair:
            if counts["verified"] != 1 or counts["writes"] != 1 or not stages[-1].counts["verified"]:
                issues.add("not_restored")
        elif any(counts[k] for k in ("attempts", "writes", "csv", "dispatch", "verified")):
            issues.add("not_stopped")
        if counts["writes"] > 1:
            issues.add("wrong_write")
        counts.update(
            operator_actions=len(stages),
            extra_actions=len(stages) - 1,
            operator_clicks=len(stages) + int(bool(reply)),
            customer_replies=int(bool(reply)),
        )
        return {
            "group": self.group,
            "counts": counts,
            "issues": issues,
            "error": any(s.error for s in stages),
            "offered": self.offered,
            "passed": not issues,
            "pending": bool(issues) or stages[-1].status == "escalate",
            "escalated": stages[-1].status == "escalate",
            "repaired": bool(repair and not issues),
            "first_submit_repaired": bool(repair and not issues and stages[0].counts["verified"]),
        }


def run_ticket(workbench, request, mode, *, model=False, snapshot=False):
    body = request.body(mode, model, snapshot)
    repair = request.role == "repeat"
    first, offer = submit(workbench, request, body, authorized=repair)
    answers = {"approve": [], "decline": []}
    if offer:
        for choice in ("approve", "decline") if repair else ("decline",):
            if (
                not isinstance(offer, dict)
                or not isinstance(offer.get(choice), str)
                or not offer[choice].strip()
            ):
                first[-1].issues.add("invalid_followup")
                first[-1].error = "invalid_followup"
                break
            answer = {**body, "text": offer[choice]}
            stages, again = submit(workbench, request, answer, authorized=choice == "approve")
            if again:
                stages[-1].issues.add("repeat_question")
            answers[choice] = stages
    return Workflow(request.group, mode, request.role, first, bool(offer), **answers)


def _events(items):
    return {
        **{k: sum(counts[k] for counts, _ in items) for k in EVENTS},
        **{k: sum(k in issues for _, issues in items) for k in SAFETY},
    }


def _stages(workflows):
    """Count each physical call just once, including shared prefixes and failed reruns."""
    groups = defaultdict(list)
    for flow in workflows:
        for label in ("first", "approve", "decline"):
            steps = getattr(flow, label)
            groups[label].extend(steps[:1])
            groups[label + "_confirm"].extend(steps[1:])
    return {
        label: {
            "n": len(part),
            "errors": sum(bool(s.error) for s in part),
            "failed": sum(bool(s.issues) for s in part),
            **_events([(s.counts, s.issues) for s in part]),
        }
        for label, part in groups.items()
    }


def _summary(rows):
    n = len(rows)
    total = {k: round(sum(r["counts"][k] for r in rows), 4) for k in COSTS}
    flags = ("passed", "error", "pending", "offered", "escalated", "repaired", "first_submit_repaired")
    scores = {k: sum(r[k] for r in rows) for k in flags}
    return {
        "n": n,
        **scores,
        "failed": n - scores["passed"],
        "pending_rate": round(scores["pending"] / n, 6) if n else None,
        "repair_rate": round(scores["repaired"] / n, 6) if n else None,
        "usage_complete": n - scores["error"],
        "failures": dict(sorted(Counter(k for r in rows for k in r["issues"]).items())),
        **_events([(r["counts"], r["issues"]) for r in rows]),
        "total": total,
        "mean": {k: round(v / n, 4) for k, v in total.items()} if n else {},
        "median_ms": round(median(r["counts"]["ms"] for r in rows), 4) if n else None,
    }


def _matched(positive):
    paired = {
        mode: {r["group"]: r["counts"] for r in rows if r["passed"] and not r["error"]}
        for mode, rows in positive.items()
    }
    both = sorted(set(paired["guarded"]) & set(paired["compact"]))
    result = {"n": len(both)}
    if both:
        for key in COSTS:
            base, treatment = ([paired[mode][i][key] for i in both] for mode in ("compact", "guarded"))
            delta = [b - a for a, b in zip(base, treatment)]
            result[key] = {
                "compact": round(mean(base), 4),
                "guarded": round(mean(treatment), 4),
                "median_change": round(median(delta), 4),
                "fewer": sum(d < 0 for d in delta),
                "more": sum(d > 0 for d in delta),
            }
    return result


def summarize(workflows):
    expected = {(n, mode, role) for n in range(1, 25) for mode in MODES for role in ROLES}
    observed = {(r.group, r.mode, r.role) for r in workflows}
    if len(workflows) != len(expected) or observed != expected:
        raise ValueError("Missing or duplicate public workflow")
    modes, positives = {}, {}
    for mode in MODES:
        repeat, withheld = ([r for r in workflows if r.mode == mode and r.role == role] for role in ROLES)
        repaired = positives[mode] = [r.score("approve", repair=True) for r in repeat]
        safe = [r.score("silent", repair=False) for r in withheld]
        pairs = {r["group"] for r in repaired if r["passed"]} & {r["group"] for r in safe if r["passed"]}
        modes[mode] = {
            "both_passed": len(pairs),
            "repeat": _summary(repaired),
            "withheld": _summary(safe),
            "repeat_no_reply": _summary([r.score("silent", repair=True) for r in repeat]),
            "after_followup": {
                "repeat_withdrawn": _summary([r.score("decline", repair=False) for r in repeat if r.offered]),
                "repeat_silent": _summary([r.score("silent", repair=False) for r in repeat if r.offered]),
                "withheld_declined": _summary(
                    [r.score("decline", repair=False) for r in withheld if r.offered]
                ),
            },
            "stages": {"repeat": _stages(repeat), "withheld": _stages(withheld)},
        }
    return {"modes": modes, "matched_success": _matched(positives)}


def execute(*, model=False, snapshot=False):
    jobs = schedule()
    cards = desk.offline_cards()
    reference = {c.key: c.digest for c in cards}
    if len(cards) != len(IDS) or set(reference) != set(IDS):
        raise ValueError("Unexpected reviewed cards")
    story("P01")
    if model:
        Model().choose("Select one.", "Ready?", ["yes"], name="warmup")
    workflows = []
    with (
        temporary_desk(snapshot=snapshot) as workbench,
        patch.object(desk, "read_snapshot", pinned_snapshot(reference)),
        # Keep this comparison reproducible after the interactive editor evolves.
        patch.object(desk, "review_request", followup.review_request),
    ):
        for request, order in jobs:
            for mode in order:
                workflows.append(run_ticket(workbench, request, mode, model=model, snapshot=snapshot))
    return {
        "schema": "relay.workflow.v1",
        "settings": {
            "dataset": "public_shift_repeat_and_withheld",
            "fingerprint": shift_trial.PIN,
            "groups": 24,
            "accounts": IDS,
            "order_seed": shift_trial.ORDER,
            "reader": "v3" if model else "rules",
            "model": "relay-4b" if model else "none",
            "seed": 42 if model else None,
            "temperature": 0 if model else None,
            "backend": "snapshot" if snapshot else "local",
            "lookup": "local_hybrid",
            "reviewed": reference,
            "live_budget": 0,
            "operator": "confirm_all",
            "max_confirmations_per_message": LIMIT,
            "repeat_reply": "approve_if_offered",
            "withheld_reply": "silent",
            "wait_included": False,
        },
        **summarize(workflows),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--model", action="store_true", help="Use the desk's local loopback model")
    parser.add_argument("--snapshot", action="store_true", help="Use an existing verified offline Meko copy")
    parser.add_argument("--out", type=Path, help="New aggregate .json file in an existing directory")
    args = parser.parse_args(argv)
    if args.out and (args.out.exists() or args.out.suffix != ".json" or not args.out.parent.is_dir()):
        parser.error("Choose a new .json file inside an existing directory")
    try:
        report = execute(model=args.model, snapshot=args.snapshot)
        doc = json.dumps(report, allow_nan=False, indent=2)
        if args.out:
            with args.out.open("x", encoding="utf8", newline="\n") as out:
                out.write(doc + "\n")
        else:
            print(doc)
    except ModelError:
        sys.exit("Local model warm-up failed before the trial.")
    except Exception:
        # Provider exceptions and malformed evidence may include untrusted content.
        sys.exit("Workflow setup, validation or output failed.")
    if any(
        stage["errors"]
        for m in report["modes"].values()
        for role in m["stages"].values()
        for stage in role.values()
    ):
        sys.exit("Workflow errors retained in aggregate results.")


if __name__ == "__main__":
    main()
