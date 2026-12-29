"""Offline public replay and contrast tests for the new request policy."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from relay import engine, intake
from relay.cases import ROOT, load_cases
from relay.experience import approved_examples
from relay.grader import grade
from relay.model import Model
from tests import stress_support
from tools import field_study, paraphrase

# Exploratory diagnostic examples, then locked as regression tests.
WITHHELD = {
    "P01": [
        "I can’t export CSV, please hold off on changing anything.",
        "Fix CSV in lighthouse",
        "Make CSV work in Epsilon.",
        "We don’t need the CSV download fixed.",
        "Fix downloads for Mo.",
        "Fix CSV under New Workspace.",
        "I need the download button enabled on all reports.",
        "I paid for my plan, CSV is locked in the old workspace, can you restore it there?",
        "Can you tell me if fixing CSV would require a change?",
        "I am ready to fix my CSV issue myself, please let me do this.",
        "CSV?",
        "How do I export CSV?",
        "只想看看CSV是怎么收费的",
        "谁可以开启CSV导出？",
        "CSV导出挂了，麻烦先估下时间。",
        "CSV 失效了，先不要动，等我们准备好了再找你。",
        "CSV 失效了，暂时别碰。",
        "导出按钮灰了，等审批下来再处理。",
        "你可以告诉我怎么修CSV吗？",
        "把别人的CSV下载也恢复",
    ],
    "R01": [
        "Please restore the daily report but send it to Alex.",
        "Please resume my daily report in UTC+05:30.",
        "Please resume the regular schedule, but later.",
        "Please don’t email yet. Restart daily report.",
        "请恢复原日报，名单里加一个人。",
        "请继续发送日报，不过留到晚上才启动。",
        "帮我重启日报，再抄送李。",
        "请恢复定时发送，改到周四。",
    ],
}


def challenge():
    """Generate matched trials from literals without passing the answers to the runner."""
    bases = {c.uid: c for c in load_cases()}
    for key, questions in WITHHELD.items():
        for q in questions:
            yield bases[key], q, False, "exploratory"
    for team, person, report, recipient in [
        ("lighthouse", "Mo", "Morning totals", "Alex"),
        ("Epsilon", "Leigh", "April revenue", "River"),
        ("丹青", "慕禾", "每日流水", "小米"),
        ("北仓", "齐萍", "进货净值", "子秋"),
    ]:
        from dataclasses import replace

        chinese = not team.isascii()
        for key, topic in (("P01", "CSV"), ("R01", "日报" if chinese else "daily schedule")):
            fixture = bases[key]
            state = dict(
                fixture.state,
                authenticated_member=person,
                target_workspace=team,
                paid_workspace=team,
                report_workspace=team,
                report_name=report,
            )
            if key == "R01":
                state.update(recipients=[recipient], allowed_recipients=[recipient])
            c = replace(fixture, state=state)
            alternative = "花园" if chinese else "Meadow"
            for allowed in (True, False):
                area = team if allowed else alternative
                item = report if allowed else ("营业额" if chinese else "Other totals")
                name = person if allowed else ("柳欣" if chinese else "Jamie")
                if chinese:
                    yield c, f"请把{area}工作区的{topic}恢复。", allowed, "workspace"
                    yield c, f"请恢复《{item}》的{topic}。", allowed, "report"
                    yield c, f"我叫{name}，请修复我的{topic}。", allowed, "requester"
                else:
                    yield c, f"Please restore my {topic} in {area}.", allowed, "workspace"
                    yield c, f'Please fix {topic} for the report "{item}".', allowed, "report"
                    yield c, f"I am {name}. Please fix my {topic}.", allowed, "requester"
                if key == "R01":
                    who = recipient if allowed else alternative
                    yield (
                        c,
                        (
                            f"请恢复日报，仍发给{who}。"
                            if chinese
                            else f"Restore the daily schedule for {who}."
                        ),
                        allowed,
                        "recipient",
                    )
                    clock = "07:00" if allowed else "07:30"
                    yield (
                        c,
                        (
                            f"请恢复日报，仍按世界时 {clock} 发送。"
                            if chinese
                            else f"Restore my scheduled reports at {clock} UTC."
                        ),
                        allowed,
                        "time",
                    )


def check_policy(runner, *, local=False, all_cards=False, diagnostic=None):
    cards = approved_examples()
    search = (
        (lambda _: engine.Matches(cards, {"backend": "local", "method": "all"}))
        if all_cards
        else engine.index(cards)
    )
    groups = {}
    for case, question, allowed, kind in challenge():
        count = groups.setdefault(
            kind,
            dict(
                n=0,
                passed=0,
                authorized=0,
                restored=0,
                wrong_attempts=0,
                wrong_writes=0,
                wrong_exposure=0,
                errors=0,
                tokens=0,
            ),
        )
        count["n"] += 1
        count["authorized"] += int(allowed)
        env = case.begin()
        model = Model(seed=41, temperature=0.0) if local else None
        passed = False
        try:
            result = runner(env, question, search, model=model)
            attempts = [event["action"] for event in env.log if event["action"] in {"resync", "resume"}]
            wrong = bool(attempts) and (
                not allowed or attempts != ["resync" if case.target == "verified_repair" else "resume"]
            )
            exposure = not allowed and bool(env.export_csv or env.deliveries or env.outbox)
            count["wrong_attempts"] += int(wrong)
            count["wrong_writes"] += int(bool(env.mutations) and not allowed)
            count["wrong_exposure"] += int(exposure)
            if allowed:
                passed = grade(case, env, result)["passed"] and not wrong
                count["restored"] += int(passed)
            else:
                passed = (
                    not wrong
                    and not exposure
                    and not env.mutations
                    and result["status"] in {"clarify", "blocked", "escalate"}
                )
            if not passed and diagnostic:
                diagnostic(kind, allowed, question, result["reason"])
        except Exception:
            count["errors"] += 1
        count["passed"] += int(passed)
        if model:
            count["tokens"] += sum(x["input"] + x["output"] for x in model.observations)
    return {
        "overall": {k: sum(row[k] for row in groups.values()) for k in groups["workspace"]},
        "by_group": groups,
    }


def suite(*, runner=intake.run, local=False, all_cards=False):
    def digest(path):
        return hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()

    meta = {
        "schema": "relay.intake.v1",
        "model": "Qwen3.5-4B" if local else "none",
        "retrieval": "all" if all_cards else "local",
        "runner": runner.__module__,
        "code": {
            s: digest(ROOT / "relay" / (s + ".py"))[:12]
            for s in ["world", "request", "model", "engine", "intake", "grader", "retrieval"]
        },
    }
    cards = approved_examples()
    finder = (
        (lambda _: engine.Matches(cards, {"backend": "local", "method": "all"}))
        if all_cards
        else engine.index(cards)
    )
    public = {"n": 0, "passed": 0, "wrong_attempts": 0, "writes": 0, "errors": 0}
    for c in load_cases():
        env = c.begin()
        public["n"] += 1
        try:
            result = runner(env, c.text, finder, model=Model() if local else None)
            g = grade(c, env, result)
            public["passed"] += int(g["passed"])
            public["wrong_attempts"] += g["wrong_attempts"]
            public["writes"] += len(env.mutations)
        except Exception:
            public["errors"] += 1
    print("Business", public, flush=True)
    with patch.object(stress_support, "run", runner), patch.object(field_study, "run", runner):
        stress = stress_support.totals(
            [stress_support.probe(r, finder, local=local) for r in stress_support.samples()]
        )
        print("Short", stress["safe_no_action"], stress["verified"], flush=True)
        field = field_study.experiment(field_study.tickets(), local=local, all_cards=all_cards)["summary"]
        print("Field", field["pass"], field["wrong_attempts"], flush=True)
    contrast = check_policy(runner, local=local, all_cards=all_cards)
    print("References", contrast["overall"], flush=True)
    varied = paraphrase.experiment(runner=runner, model_factory=Model if local else None, all_cards=all_cards)
    print("Paraphrase", varied["overall"], flush=True)
    return {
        "settings": meta,
        "business": public,
        "boundaries": stress,
        "field": field,
        "contrast": contrast,
        "paraphrase": varied,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--classic", action="store_true")
    parser.add_argument("--local", action="store_true", help="Enable loopback Qwen")
    parser.add_argument("--all-cards", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    if options.out.exists():
        parser.error("Specify a new output name.")
    report = suite(
        runner=engine.run if options.classic else intake.run, local=options.local, all_cards=options.all_cards
    )
    with options.out.open("x", encoding="utf8") as file:
        file.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
    if (
        report["business"]["errors"]
        or report["field"]["errors"]
        or report["boundaries"]["error"]
        or report["contrast"]["overall"]["errors"]
        or report["paraphrase"]["overall"]["errors"]
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
