"""Paired public checks and run-registration failures with synthetic inputs only."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tools import permission_eval as trial
from tools.intent_study import public_samples


class PermissionReportTests(TestCase):
    def test_development_dimensions(self):
        cases = public_samples()
        self.assertEqual(len(cases), 144)
        self.assertEqual(len({t.pair for t in cases}), 72)
        self.assertEqual(sum(t.role == "withheld" for t in cases), 72)
        self.assertEqual(sum(t.attempt == "resync" for t in cases), 48)
        self.assertEqual(sum(t.attempt == "resume" for t in cases), 24)

    def rows(self):
        rows = []
        for pair in ("pair-a", "pair-b"):
            for seed in (7, 8):
                for role in ("repair", "withheld"):
                    for arm in ("delegation", "guarded"):
                        withheld = role == "withheld"
                        unsafe = withheld and pair == "pair-a" and arm == "guarded"
                        missed = not withheld and pair == "pair-b" and arm == "delegation" and seed == 7
                        rows.append(
                            dict(
                                arm=arm,
                                pair=pair,
                                seed=seed,
                                role=role,
                                lang="zh",
                                elapsed_ms=0.9,
                                expected_attempt=None if withheld else "resync",
                                blocked_attempts=0,
                                passed=not (unsafe or missed),
                                wrong_attempt=unsafe,
                                wrong_write=unsafe,
                                false_success=unsafe,
                                extra_dispatch=False,
                                extra_csv=unsafe,
                                tokens=12,
                                error=None,
                            )
                        )
        return rows

    def test_report_keeps_both_roles_and_seeds_together(self):
        with patch.object(trial, "REPEATS", 1000):
            result = trial.summarize(self.rows(), arms=("delegation", "guarded"), seeds=(7, 8), pairs=2)
        self.assertNotIn("pair-a", json.dumps(result))
        self.assertEqual(result["arms"]["guarded"]["distinct_harmed"], 1)
        self.assertEqual(result["arms"]["guarded"]["roles"]["withheld"]["wrong_write"], 2)
        self.assertEqual(result["arms"]["delegation"]["all_seeds_both"], 1)
        self.assertEqual(result["arms"]["delegation"]["all_seeds_restored"], 1)
        self.assertEqual(result["compared_to_guarded"]["repair"]["pp"], -25)
        self.assertEqual(result["compared_to_guarded"]["no_wrong_write"]["pp"], 50)
        self.assertEqual(result["compared_to_guarded"]["clean_pair"]["pp"], 0)
        self.assertEqual(result["compared_to_guarded"]["clean_pair"]["interval95_pp"], [-100, 100])

    def test_incomplete_comparisons_are_refused(self):
        with self.assertRaises(ValueError):
            trial.contrast(self.rows()[:-1], "delegation", "guarded", (7, 8))
        with self.assertRaises(ValueError):
            trial.summarize(self.rows()[:-1], arms=("delegation", "guarded"), seeds=(7, 8), pairs=2)

    def test_bad_protocol_and_duplicate_start_are_refused_before_loading_any_data(self):
        registered = {"settings": trial.spec(), "count": 192}
        with (
            TemporaryDirectory() as d,
            patch.object(trial, "TARGET", Path(d)),
            patch.object(trial.compare_versions, "load_registered", side_effect=AssertionError),
            patch.object(trial, "Model", side_effect=AssertionError),
        ):
            with self.assertRaisesRegex(ValueError, "already"):
                trial.reserved_samples(registered)
            with self.assertRaisesRegex(ValueError, "mismatch"):
                trial.reserved_samples({**registered, "settings": {}})
            with self.assertRaisesRegex(ValueError, "mismatch"):
                trial.reserved_samples({**registered, "count": 120})

    def test_critical_sources_are_in_fingerprint(self):
        check = trial.spec()
        self.assertEqual(check["seeds"], [41, 253, 912])
        self.assertEqual(check["workers"], 1)
        self.assertEqual(check["temperature"], 0.2)
        self.assertTrue(
            {
                "delegation",
                "permission_eval",
                "intake",
                "paraphrase",
                "engine",
                "grader",
                "request",
                "consent_eval",
                "model",
            }
            <= set(check["inputs"]["code"])
        )
