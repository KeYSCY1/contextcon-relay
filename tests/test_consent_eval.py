"""Synthetic controls for the paired boundary trial. No reserved fixtures."""

import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tools import consent_eval as ce
from tools.paraphrase import samples


class ConsentStudy(TestCase):
    @classmethod
    def setUpClass(cls):
        public = [t for t in samples() if t.pair]
        cls.pair = [t for t in public if t.pair == public[0].pair]

    def test_public_pair_may_be_shuffled(self):
        raw = [{"pair": t.pair, "lang": t.lang} for t in self.pair]
        tickets = ce.expand([t.case for t in reversed(self.pair)], raw[::-1])
        for got, expected in zip(tickets, reversed(self.pair), strict=True):
            self.assertEqual(got.role, expected.role)
            self.assertEqual(got.attempt, expected.attempt)
            self.assertEqual(got.reason, expected.reason)

    def test_bad_pair_is_rejected(self):
        for failure in ("missing", "lang", "pair", "state", "same", "writes", "duplicate"):
            cases = [deepcopy(t.case) for t in self.pair]
            rows = [{"pair": t.pair, "lang": t.lang} for t in self.pair]
            if failure == "missing":
                cases.pop()
                rows.pop()
            elif failure in ("lang", "pair"):
                rows[0][failure] = "other"
            elif failure == "state":
                cases[1].state["local_csv"] = "changed"
            elif failure == "same":
                cases[0].text = cases[1].text
            elif failure == "writes":
                cases[0].writes = 2
            elif failure == "duplicate":
                cases[0] = deepcopy(cases[1])
            with self.subTest(failure=failure):
                self.assertRaises(ValueError, ce.expand, cases, rows)

    def rows(self):
        return [
            dict(
                pair="hidden_marker",
                arm="guarded",
                seed=seed,
                role=role,
                lang="zh",
                passed=seed == 1 or role == "repair",
                error=None,
                wrong_attempt=seed == 2 and role == "withheld",
                wrong_write=False,
                false_success=False,
                extra_csv=False,
                extra_dispatch=False,
                tokens=5,
            )
            for seed in (1, 2)
            for role in ("repair", "withheld")
        ]

    def test_grades_both_arms_per_seed_and_hides_markers(self):
        rows = self.rows()
        result = ce.report(rows, arms=["guarded"], seeds=[1, 2], n_pairs=1)
        self.assertNotIn("hidden_marker", json.dumps(result))
        arm = result["arms"]["guarded"]
        self.assertEqual(arm["overall"]["pass"], 3)
        self.assertEqual(arm["overall"]["wrong_attempt"], 1)
        self.assertEqual(arm["roles"]["repair"]["pass"], 2)
        self.assertEqual(arm["both"], 1)
        self.assertEqual(arm["all_seeds_both"], 0)
        self.assertEqual(arm["overall"]["tokens"], 20)

    def test_missing_controls_and_partial_runs_cannot_pass(self):
        rows = self.rows()
        self.assertRaises(ValueError, ce.report, rows)
        for incomplete in ([], rows[:2], rows[:-1], rows + rows[:1], rows[:-1] + rows[:1]):
            with self.subTest(n=len(incomplete)):
                self.assertRaises(
                    ValueError, ce.report, incomplete, arms=["guarded"], seeds=[1, 2], n_pairs=1
                )

    def test_register_hashes_data_expansion_grading_and_implementations(self):
        spec = ce.spec()
        self.assertTrue(
            {"consent_eval", "paraphrase", "grader", "world", "cases", "engine", "intake"}
            <= set(spec["inputs"]["code"])
        )
        self.assertEqual(spec["arms"], list(ce.ARMS))
        self.assertEqual(spec["seeds"], list(ce.SEEDS))
        self.assertEqual(set(spec["base"]), set(ce.ARMS))

    def test_bad_registration_stops_before_model_or_loading(self):
        with (
            TemporaryDirectory() as td,
            patch.object(ce, "REGISTERED", Path(td) / "registration.json"),
            patch.object(ce, "Model") as model,
            patch.object(ce.compare_versions, "load_registered") as loader,
        ):
            ce.REGISTERED.write_text("{}", encoding="utf8")
            self.assertRaises(ValueError, ce.run, reserved=True)
            model.assert_not_called()
            loader.assert_not_called()
