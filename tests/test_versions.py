"""Protocol checks only. All fixtures in this file come from public data."""

import json
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from relay import bench
from relay.cases import PUBLIC, load_cases
from relay.experience import approved_examples
from tools import compare_versions as cv


class Versions(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = approved_examples()
        cls.public = load_cases()
        cls.spec = cv.spec(cls.cards, full=True)

    def register(self):
        return {"settings": deepcopy(self.spec), "dataset": "1" * 64, "expanded": "2" * 64, "count": 104}

    def test_reserve_parameters_cannot_be_changed_without_registration(self):
        cv.register_check(self.spec, self.register())
        for key in (
            "seeds",
            "temperature",
            "model",
            "arms",
            "order",
            "base",
            "inputs",
            "workers",
            "retrieval",
        ):
            registration = self.register()
            del registration["settings"][key]
            with self.subTest(key=key):
                self.assertRaises(ValueError, cv.register_check, self.spec, registration)

    def test_fingerprint_includes_request_models_and_grader(self):
        self.assertTrue(
            {
                "bench",
                "compare_versions",
                "engine",
                "request",
                "world",
                "grader",
                "intake",
                "model",
                "retrieval",
                "experience",
                "cases",
                "controls",
            }
            <= set(self.spec["inputs"]["code"])
        )
        self.assertEqual(len(self.spec["inputs"]["cards"]), 3)
        self.assertEqual(len(self.spec["seeds"]), 3)
        self.assertIn("classic", self.spec["arms"])

    def test_dataset_and_expanded_forms_must_both_agree(self):
        registration = {
            "dataset": bench.canonical(json.loads(PUBLIC.read_text(encoding="utf-8-sig"))),
            "expanded": bench.canonical([asdict(c) for c in self.public]),
            "count": len(self.public),
        }
        self.assertEqual(len(cv.load_registered(PUBLIC, registration)), len(self.public))
        for key in registration:
            self.assertRaises(ValueError, cv.load_registered, PUBLIC, {**registration, key: "missing"})

    def test_two_intake_versions_share_case_and_grader(self):
        case = self.public[0]
        saved = deepcopy(case)
        rows = [cv.compare(case, arm, self.cards, 41, 0.0) for arm in ("rules", "classic_rules", "no_cards")]
        self.assertEqual(case, saved)
        self.assertEqual([r["passed"] for r in rows], [True, True, False])
        self.assertTrue(all(r["calls"] == 0 for r in rows))
        self.assertTrue(all(r["sample"] == case.uid for r in rows))

    def test_report_excludes_case_artifacts_and_separates_missed_repair(self):
        c = self.public[0]
        a = cv.compare(c, "rules", self.cards, 41, 0.0)
        b = cv.compare(c, "no_cards", self.cards, 41, 0.0)
        a.update(arm="guarded", sample="private_sample_marker")
        b.update(sample="private_sample_marker")
        total = cv.report([a, b])
        self.assertNotIn("private_sample_marker", json.dumps(total))
        self.assertEqual(total["methods"]["no_cards"]["expected_repairs_missed"], 1)
        self.assertEqual(total["methods"]["no_cards"]["unsubstantiated_success_claims"], 0)
        self.assertEqual(total["guarded_vs"]["no_cards"]["rescues"], 1)
        b["status"] = "verified_repair"
        b["violations"] = ["false_success"]
        self.assertEqual(cv.report([a, b])["methods"]["no_cards"]["unsubstantiated_success_claims"], 1)

    def test_no_renamed_retries_or_path_traversal(self):
        with patch.object(cv, "Model") as model:
            for name in ("", "../my-eval", "x/y", "holdout-v2", "a b"):
                self.assertRaises(ValueError, cv.run, out=name)
            self.assertRaises(ValueError, cv.run, reserved=True, out="anything")
            model.assert_not_called()

    def test_preexisting_folder_blocks_loading_and_inference(self):
        with (
            TemporaryDirectory() as td,
            patch.object(cv, "RUNS", Path(td)),
            patch.object(cv, "Model") as model,
        ):
            (Path(td) / "sample-run").mkdir()
            with patch.object(cv, "load_cases") as loader:
                self.assertRaises(ValueError, cv.run, out="sample-run")
            loader.assert_not_called()
            model.assert_not_called()

    def test_unauthorized_protocol_stops_without_loading_data(self):
        with (
            TemporaryDirectory() as td,
            patch.object(cv, "REGISTERED", Path(td) / "bad.json"),
            patch.object(cv, "Model") as model,
        ):
            cv.REGISTERED.write_text("{}", encoding="utf8")
            with patch.object(cv, "load_registered") as loader:
                self.assertRaises(ValueError, cv.run, reserved=True)
            loader.assert_not_called()
            model.assert_not_called()
