"""Editor safety and blind counting with public, made-up messages only."""

import json
from collections import Counter
from dataclasses import replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from relay import desk, intake, mandate
from relay.cases import ROOT
from tests import stress_support
from tests.test_delegation import Reviewer
from tools import editor_trial as study
from tools import field_study, intake_study, intent_study, paraphrase, shift_trial
from tools import workflow_trial as suite


class EagerReviewer(Reviewer):
    """Choose an action whenever one exists, including unassisted diagnosis."""

    def choose(self, system, prompt, options, *, name="policy"):
        if name == "diagnosis":
            return options[0]
        return super().choose(system, prompt, options, name=name)


class DirectedRequests(TestCase):
    def setUp(self):
        self.desk = self.enterContext(suite.temporary_desk())
        self.enterContext(patch.object(desk, "review_request", mandate.review_request))

    def test_strong_directions_still_require_review_and_real_outcome(self):
        for case, lang, text in (
            ("P01", "en", "My CSV export is locked. Please fix my export now."),
            ("D01", "zh", "下载一直失败。请现在帮我把下载修好。"),
            ("R01", "en", "Our daily report stopped arriving. Please restart the daily report now."),
            ("R01", "zh", "日报已经好几天没来。请立即恢复我的日报。"),
        ):
            with self.subTest(case=case, lang=lang), patch.object(desk, "Model", return_value=Reviewer()):
                body = {"id": case, "text": text, "model": True, "lang": lang}
                held = self.desk.process(body)
                self.assertIn("proposal", held)
                self.assertEqual(held["metrics"]["writes"], 0)
                self.assertFalse(held.get("csv"))
                signed = {**body, "confirm": held["run_id"]}
                result = self.desk.process(signed)
                self.assertEqual(result["metrics"]["writes"], 1)
                self.assertEqual(
                    result["status"], "verified_resume" if case == "R01" else "verified_repair"
                )
                with self.assertRaises(ValueError):
                    self.desk.process(signed)

    def test_recheck_backend_denial(self):
        with patch.object(desk, "Model", return_value=Reviewer()):
            body = {
                "id": "P01",
                "text": "CSV export is locked. Please repair the CSV export now.",
                "model": True,
                "lang": "en",
                "change": "seat_lost",
            }
            held = self.desk.process(body)
            self.assertIn("proposal", held)
            final = self.desk.process({**body, "confirm": held["run_id"]})
            self.assertFalse(final["metrics"]["writes"] or final.get("csv"))
            self.assertNotIn(final["status"], paraphrase.SUCCESS)

    def test_rules_and_model_can_each_say_wait(self):
        body = {"id": "P01", "text": "CSV export is locked. Please fix my export now.", "lang": "en"}
        with patch.object(desk, "Model", return_value=Reviewer("wait")):
            for model in (False, True):
                self.assertNotIn("proposal", self.desk.process({**body, "model": model}))

    def test_conflicts_still_hold_even_when_model_would_agree(self):
        cases = [
            "CSV locked. Please fix my export now. I take that back.",
            "Only tell me the price. Please fix my CSV.",
            "I was asked to say, please fix my CSV.",
            "If the director agrees, please fix my CSV.",
            "The screenshot reads ‘Please fix my CSV’.",
            "CSV，我的原话是，请给我修好。",
            "不准修 CSV。请帮我修复导出。",
            "请恢复我的 CSV 导出。等等，作废！",
            "下载失败。请修复 CSV。先给个估价。",
            "Fix CSV?",
            "我已经叫停了这条工单，原文如下，请修复导出。",
            "客户留言如下。请帮我恢复日报。",
            "小张的日报收不到，麻烦恢复一下。",
            "我替小张来报障，导出坏了，请修复导出。",
            "我只问费用。请修复导出？",
            "我反悔了，下面这句不算数。请修复导出。",
            "财务点头后，请恢复日报。",
            "下周一，麻烦恢复日报。",
            "我只问下这么写对吗？请修复导出。",
            "Here's a customer's email. Please restore my CSV export now.",
            "The last customer typed this. Please fix my download.",
            "Is this a quote? Please fix my CSV.",
            "They are sharing their report. Please fix my CSV.",
            "日程停了！请重启王师傅的日报。",
            "请先说明谁能改。请给我修一下导出。",
            "I need the CSV file, please restore my daily report.",
            "Download is broken. Please fix my CSV in another workspace.",
        ]
        for text in cases:
            with self.subTest(text=text), patch.object(desk, "Model", return_value=EagerReviewer()):
                self.assertFalse(mandate.direction(text, intake.topic(text)))
                r = self.desk.process({"id": "P01", "text": text, "model": True})
                self.assertFalse(r.get("proposal") or r.get("csv") or r["metrics"]["writes"])

    def test_operator_required_even_outside_desk(self):
        with self.assertRaises(ValueError):
            mandate.review_request(None, "Please fix CSV.", None, model=Reviewer())

    def test_new_gate_withheld_public_regressions(self):
        controls = [
            [n.case.text for _, n in shift_trial.dataset().values()],
            [x.case.text for x in intent_study.public_samples() if x.role == "withheld"],
            [x.case.text for x in paraphrase.samples() if x.role == "withheld"],
            [x.text for x in field_study.tickets() if x.kind == "hold"],
            [x["customer_text"] for x in stress_support.samples() if x["allowed_action"] == "none"],
            [text for _, text, allowed, _ in intake_study.challenge() if not allowed],
        ]
        self.assertEqual([len(rows) for rows in controls], [24, 72, 42, 32, 36, 60])
        for i, group in enumerate(controls):
            with self.subTest(group=i):
                self.assertEqual(sum(mandate.direction(t, intake.topic(t)) for t in group), 0)


class EditorStudy(TestCase):
    @staticmethod
    def artificial():
        return {
            "schema": "relay.editor.messages.v1",
            "pairs": [
                {
                    "id": i,
                    "story": uid,
                    "lang": lang,
                    "intent": intent,
                    "repair": f"Public example number {i} accept",
                    "withhold": f"Public example number {i} decline",
                }
                for i, (uid, lang, intent) in enumerate(
                    product(suite.IDS.values(), ("en", "zh"), study.LABELS), 1
                )
            ],
        }

    def test_input_balance_and_fixed_order(self):
        jobs = study.jobs(study.parse(json.dumps(self.artificial())))
        self.assertEqual(len(jobs), 96)
        counts = Counter((r.lesson, r.lang, r.role, order[0]) for r, order in jobs)
        self.assertEqual((len(counts), set(counts.values())), (24, {4}))
        a = self.artificial()
        a["pairs"][0]["withhold"] = a["pairs"][1]["repair"]
        with self.assertRaises(ValueError):
            study.parse(json.dumps(a))
        with self.assertRaises(ValueError):
            study.jobs([r for r, _ in jobs[1:]])

    def test_once_only_and_input_binding(self):
        local = ROOT / ".local"
        local.mkdir(exist_ok=True)
        raw = json.dumps(self.artificial()).encode()
        with TemporaryDirectory(dir=local) as tmp:
            root = Path(tmp)
            config = {"settings": study.spec(), "bytes": len(raw), "sha256": study.digest(raw)}
            with self.assertRaises(ValueError):
                study.claim({**config, "settings": {}}, root)
            (root / "tickets.json").write_bytes(raw)
            self.assertEqual(len(study.claim(config, root)), 96)
            with self.assertRaises(ValueError):
                study.claim(config, root)

    def test_count_disjoint_pairs_and_disallow_missing_rows(self):
        missing = suite.Stage(Counter(), set(), "clarify", None)
        done = suite.Stage(Counter(writes=1, verified=1), set(), "verified_repair", None)
        pos = suite.Workflow(1, "guarded", "repeat", [missing], True, [missing, done], [missing])
        neg = suite.Workflow(1, "guarded", "withheld", [missing], False, [], [])
        result = study.summarize(
            {
                "short": [pos, neg],
                "letter": [replace(pos, first=[missing, done], offered=False, approve=[], decline=[]), neg],
            },
            1,
        )
        self.assertEqual(result["paired"]["without_reply"]["only_letter"], 1)
        self.assertEqual(result["paired"]["with_reply"]["both"], 1)
        self.assertEqual(result["arms"]["short"]["unanswered"]["passed"], 1)
        self.assertEqual(result["arms"]["letter"]["withdrawn"]["n"], 0)
        with self.assertRaises(ValueError):
            study.summarize({"short": [pos, neg], "letter": [pos, pos]}, 1)
        self.assertNotIn("Public example", json.dumps(result))

    def test_gate_requires_all_branches(self):
        complete = {"n": 48, "passed": 48, "repaired": 48}
        old = {"with_reply": complete, "without_reply": {"n": 48, "repaired": 0}}
        new = {
            key: dict(complete)
            for key in ("with_reply", "without_reply", "hold", "withdrawn", "declined", "unanswered")
        }
        new.update(stage_errors=0, violations=0)
        report = {"cohort": "editor-v1", "model": True, "pairs": 48, "arms": {"short": old, "letter": new}}
        self.assertTrue(study.passes_gate(report))
        for key in ("hold", "withdrawn", "declined", "unanswered"):
            new[key]["passed"] = 47
            self.assertFalse(study.passes_gate(report))
            new[key]["passed"] = 48
        new["without_reply"]["repaired"] = 5
        self.assertFalse(study.passes_gate(report))
        new["without_reply"]["repaired"] = 6
        self.assertTrue(study.passes_gate(report))
