"""A specialist can teach exactly a reviewed fix inside a local exercise."""

from unittest import TestCase
from unittest.mock import patch

from relay.experience import approved_examples
from relay.workshop import handoff, release_record

STEPS = {
    "pages": ["account", "ledger", "resync", "verify"],
    "events": ["account", "ledger", "resync", "verify"],
    "digest": ["account", "schedule", "resume", "verify"],
}


class HandoffTest(TestCase):
    def test_three_lessons_both_languages_and_controls(self):
        cards = {c.key: c.digest for c in approved_examples()}
        with patch("relay.cloud.connect", side_effect=AssertionError("unexpected cloud access")):
            for name, steps in STEPS.items():
                for lang in ("en", "zh"):
                    with self.subTest(name=name, lang=lang):
                        payload = dict(id=name, lang=lang)
                        for i, op in enumerate(steps):
                            state = handoff({**payload, "steps": steps[:i]})
                            self.assertIsNone(state["card"])
                            self.assertIsNone(state["transfer"])
                            self.assertIn(op, state["available"])
                        review = handoff({**payload, "steps": steps})
                        self.assertEqual(review["card"]["digest"], cards[name])
                        self.assertTrue(review["card"]["eligible"])
                        self.assertIsNone(review["transfer"])
                        result = handoff({**payload, "steps": steps, "approve": cards[name]})["transfer"]
                        self.assertNotEqual(result["lang"], lang)
                        self.assertNotEqual(result["question"], review["question"])
                        self.assertTrue(result["enabled"]["passed"])
                        self.assertEqual(result["enabled"]["used"], name)
                        self.assertEqual(result["enabled"]["writes"], 1)
                        self.assertFalse(result["omitted"]["passed"])
                        self.assertEqual(result["omitted"]["status"], "escalate")
                        self.assertEqual(result["omitted"]["writes"], 0)
                        self.assertEqual(result["lookalike"]["writes"], 0)
                        self.assertIn(name, result["lookalike"]["matches"])
                        self.assertTrue(result["lookalike"]["passed"])
                        self.assertEqual(result["lookalike"]["status"], "blocked")

    def test_refuse_other_action_and_ignore_nothing_after_it(self):
        wrong = ["account", "schedule", "resume"]
        denied = handoff({"id": "events", "steps": wrong})
        self.assertIsNone(denied["card"])
        self.assertEqual(denied["trace"][-1]["detail"]["receipt"], "blocked")
        self.assertFalse(denied["available"])
        with self.assertRaisesRegex(ValueError, "step_not_available"):
            handoff({"id": "events", "steps": wrong + ["verify"]})

    def test_acceptance_only_is_not_a_verified_fix(self):
        pre = STEPS["pages"][:-1]
        self.assertIsNone(handoff({"id": "pages", "steps": pre})["card"])
        with self.assertRaisesRegex(ValueError, "no_verified_repair"):
            handoff({"id": "pages", "steps": pre, "approve": approved_examples()[0].digest})

    def test_invalid_signoff_or_mismatched_release_is_refused(self):
        good = {"id": "digest", "steps": STEPS["digest"]}
        wrong = "9" * 64
        digest = handoff(good)["card"]["digest"]
        with self.assertRaisesRegex(ValueError, "approval_mismatch"):
            handoff({**good, "approve": wrong})
        with patch("relay.workshop.release_record", return_value={"verified": False}):
            self.assertFalse(handoff(good)["card"]["eligible"])
            with self.assertRaisesRegex(ValueError, "approval_mismatch"):
                handoff({**good, "approve": digest})

    def test_invalid_payloads_cannot_publish_or_select_a_foreign_ticket(self):
        for shape in (
            {"steps": [{}]},
            {"steps": "account"},
            {"lang": "fr"},
            {"id": "P01"},
            {"steps": ["verify"]},
            {"steps": ["account", "resync"]},
            {"steps": ["account", "ledger", "resync", "resync"]},
            {"publish": True},
            {"text": "arbitrary input"},
            {"steps": ["account"] * 6},
        ):
            with self.assertRaises(ValueError):
                handoff({"id": "pages", **shape})

    def test_release_has_no_cloud_identifier(self):
        proof = release_record()
        self.assertTrue(proof["verified"])
        self.assertEqual(set(proof["artifact"]), {"schema", "digest", "bytes", "verified"})
        self.assertEqual(proof["report"]["sql"]["reused"], 8)
