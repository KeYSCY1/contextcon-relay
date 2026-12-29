"""Interactive, stateless specialist handoff. No network or arbitrary code execution.

Each request replays the operator's choices in a fresh synthetic workspace. The
review button is a simulation scoped to that replay and cannot publish anything.
"""

from __future__ import annotations

import json
from dataclasses import replace
from functools import lru_cache

from .cases import ROOT, Case
from .demo import public_cases, story
from .engine import index
from .experience import LESSONS, Card, teach, validate
from .grader import grade
from .intake import run
from .release import checksum, encoded, local_report
from .request import inspect_request, lexical
from .world import WRITES, Workspace

SOURCE = {"pages": "P01", "events": "D01", "digest": "R01"}
NEXT = {"pages": "P06", "events": "D04", "digest": "R01"}
COUNTER = {"pages": "P02", "events": "D02", "digest": "R04"}
PENDING = {
    "pages": (
        "I paid for this workspace, but my CSV export is locked. Please fix it.",
        "这个工作区已付费，但 CSV 导出被锁定，请帮我修复。",
    ),
    "events": (
        "My CSV export stopped working after I changed plans twice. Please restore it.",
        "我连续更换了两次套餐，CSV 导出忽然停了，请修好它。",
    ),
    "digest": (
        "The daily report stopped after a data outage. Please resume the normal schedule.",
        "数据源故障后日报停止了。请帮我恢复原来的定时投递。",
    ),
}
REPEAT = {
    "pages": (
        "Our CSV downloads still ask us to upgrade. Please fix export access.",
        "升级后下载 CSV 还是提示升级，请恢复导出功能。",
    ),
    "events": (
        "I changed our subscription again and now CSV exports fail. Can you fix access?",
        "套餐换了两次，CSV 导出又被锁了，能帮我们修一下吗？",
    ),
    "digest": (
        "Can you restart our scheduled report? The connection is working again.",
        "连接已经恢复，帮我们重启定时报表邮件。",
    ),
}


@lru_cache(maxsize=1)
def release_record() -> dict:
    """Replay the public aggregate and compare with a prior cloud receipt, never a fresh fetch."""
    record = json.loads((ROOT / "docs/agents/runs/release.json").read_text(encoding="utf-8"))
    data = encoded(local_report())
    receipt = record["meko"]
    if (
        encoded(record["report"]) != data
        or checksum(data) != receipt["digest"]
        or len(data) != receipt["bytes"]
    ):
        return {"verified": False}
    return {"verified": True, "artifact": receipt, "stores": record["stores"], "report": record["report"]}


def _allowed(env: Workspace):
    if not env.log:
        return ["account"]
    if env.log[-1]["action"] == "verify":
        return []
    if env.receipts:
        return ["verify"]
    # No write unless the required read is present. Business authorization is
    # enforced again by the service; at most one attempted modification.
    used = {r["action"] for r in env.log}
    if used & WRITES:
        return []
    actions = [k for k in ("ledger", "schedule") if k not in used]
    if "ledger" in used:
        actions.append("resync")
    if "schedule" in used:
        actions.append("resume")
    return actions


def _extract(env: Workspace) -> Card:
    """Choose a teaching template from successful operations, never a case ID."""
    # The sandbox keeps three reviewed descriptive templates. A novel condition
    # must fail review instead of silently inheriting a historical approval.
    learned = []
    for lesson in LESSONS.values():
        if env.mutations != [lesson.action] or lesson.read not in {e["action"] for e in env.log}:
            continue
        if any(k not in env.observed for k in lesson.conditions):
            continue
        try:
            candidate, _ = teach(lesson, source=env)
        except ValueError:
            continue
        if validate(candidate)["passed"]:
            learned.append(candidate)
    if len(learned) != 1:
        raise ValueError("ambiguous_or_unverified")
    return learned[0]


def _case(key: str, *, counter: bool, lang: str) -> Case:
    uid = (COUNTER if counter else NEXT)[key]
    raw = public_cases()[uid]
    tenant = "changed-example" if counter else "independent-example"
    state = {
        **raw.state,
        "authenticated_member": "control-customer" if counter else "different-customer",
        "paid_workspace": tenant,
        "target_workspace": tenant,
        "report_workspace": tenant,
    }
    if key == "digest":
        state.update(
            {
                "slot": "2027-01-03T08:00:00Z",
                "allowed_recipients": ["reader", "backup"],
                "recipients": ["reader", "unapproved" if counter else "backup"],
            }
        )
    return replace(raw, state=state, text=REPEAT[key][lang == "zh"])


def _exercise(c: Case, cards: list[Card]) -> dict:
    env = c.begin()
    result = run(env, c.text, index(cards))
    validation = grade(c, env, result)
    return {
        "status": result["status"],
        "reason": result["reason"],
        "used": result["used"],
        "writes": result["metrics"]["writes"],
        "passed": validation["passed"],
        "actions": [r["action"] for r in env.log],
        "position": result["facts"].get("position"),
        "matches": result["trace"][1]["detail"]["matches"],
        "trace": env.log,
    }


def handoff(payload: dict, *, on_review=None) -> dict:
    if set(payload) - {"id", "lang", "steps", "approve"}:
        raise ValueError("invalid_exercise")
    key = payload.get("id")
    lang = payload.get("lang", "en")
    chosen = payload.get("steps", [])
    approval = payload.get("approve")
    if (
        not isinstance(key, str)
        or key not in SOURCE
        or lang not in ("zh", "en")
        or not isinstance(chosen, list)
        or len(chosen) > 5
        or any(type(s) is not str for s in chosen)
    ):
        raise ValueError("invalid_input")
    question = PENDING[key][lang == "zh"]
    c = story(SOURCE[key], question, lang)
    env = c.begin()
    scope = inspect_request(question)
    intent = lexical(scope.text)
    for op in chosen:
        if op not in _allowed(env):
            raise ValueError("step_not_available")
        if op in WRITES:
            expected = "resume" if intent == "digest" else "resync"
            if op != expected or scope.permit(intent):
                # Refuse operations outside the expert's authorized request.
                env.mark(op, {"receipt": "blocked", "reason": "outside_request"}, "expert")
                continue
        env.perform(op, "expert" if op != "verify" else "customer")
        if op == "account":
            env.observed["move_requested"] = intent == "move"
    result = {
        "id": key,
        "question": question,
        "steps": [r["action"] for r in env.log],
        "trace": env.log,
        "available": _allowed(env),
        "card": None,
        "transfer": None,
    }
    if not env.log or env.log[-1]["action"] != "verify" or not env.log[-1]["detail"].get("verified"):
        if approval is not None:
            raise ValueError("no_verified_repair")
        return result
    if not grade(c, env, {"status": "verified_resume" if env.mutations == ["resume"] else "verified_repair"})[
        "passed"
    ]:
        raise ValueError("unverified_fix")
    card = _extract(env)
    checks = validate(card)
    has_receipt = release_record()
    release = next(
        (x for x in has_receipt.get("report", {}).get("procedures", []) if x["revision"] == card.digest), None
    )
    result["card"] = {
        "id": card.key,
        "digest": card.digest,
        "eligible": release is not None,
        "when": dict(card.when),
        "checks": len(checks["cases"]),
        "release": release,
    }
    if approval is not None:
        if approval != card.digest or not release or not checks["passed"]:
            raise ValueError("approval_mismatch")
        lang2 = "en" if lang == "zh" else "zh"
        repeat = _case(card.key, counter=False, lang=lang2)
        negative = _case(card.key, counter=True, lang=lang2)
        if on_review is not None:
            # The explicit cloud route receives two sealed workspaces and a
            # digest for post-run comparison. Never forward card bytes here.
            result["transfer"] = on_review(repeat, negative, lang2, card.digest)
            return result
        # The default offline route shares a serialized procedure.
        shared = Card.from_wire(card.wire())
        result["transfer"] = {
            "question": repeat.text,
            "lang": lang2,
            "enabled": _exercise(repeat, [shared]),
            "omitted": _exercise(repeat, []),
            "lookalike": _exercise(negative, [shared]),
        }
    return result
