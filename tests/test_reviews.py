"""Overlapping customer messages and operator checks in the local desk."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from relay import desk
from relay.followup import REPLIES
from relay.meko import MekoError
from relay.reviews import ReviewBook, StaleReview
from tools.workflow_trial import temporary_desk


def message(ticket="P01", lang="en", yes=True):
    key = "digest" if ticket == "R01" else "export"
    return dict(id=ticket, lang=lang, text=REPLIES[lang][key][0 if yes else 1])


class ReviewSequence(TestCase):
    def setUp(self):
        self.app = self.enterContext(temporary_desk())

    def signed(self, ticket="P01", lang="en"):
        body = message(ticket, lang)
        result = self.app.process(body)
        self.assertFalse(result["metrics"]["writes"] or result["csv"])
        self.assertEqual(result.get("proposal"), "resume" if ticket == "R01" else "resync")
        return {**body, "confirm": result["run_id"]}

    def test_refusal_supersedes_every_open_ticket_preview(self):
        for ticket in ("P01", "D01", "R01"):
            for lang in REPLIES:
                with self.subTest(ticket=ticket, lang=lang):
                    old = self.signed(ticket, lang)
                    refusal = self.app.process(message(ticket, lang, False))
                    self.assertFalse(
                        refusal["metrics"]["writes"] or refusal["csv"] or refusal.get("proposal")
                    )
                    with self.assertRaises(StaleReview):
                        self.app.process(old)
        self.assertEqual(self.app.store.summary()["writes"], 0)

    def test_only_latest_custom_message_on_same_ticket_matters(self):
        old = self.signed()
        unrelated = self.signed("D01")
        self.app.process(message("P01", "zh", False))
        fresh = self.signed()
        with self.assertRaises(StaleReview):
            self.app.process(old)
        for current in (unrelated, fresh):
            repaired = self.app.process(current)
            self.assertTrue(repaired["csv"])
            self.assertEqual(repaired["metrics"]["writes"], 1)
            with self.assertRaises(StaleReview):
                self.app.process(current)
        self.assertFalse(self.app._reviews._latest)

    def test_even_an_unanswered_clarification_replaces_an_earlier_review(self):
        old = self.signed()
        self.app.process(dict(id="P01", text="My CSV export stopped working."))
        with self.assertRaises(StaleReview):
            self.app.process(old)

    def test_a_late_model_or_snapshot_failure_cannot_revive_an_old_grant(self):
        previous = self.signed()
        with patch.object(desk, "Model", side_effect=TimeoutError()), self.assertRaises(TimeoutError):
            self.app.process({**message(yes=False), "model": True})
        with self.assertRaises(StaleReview):
            self.app.process(previous)
        self.assertFalse(self.app._reviews._latest)

    def test_refusal_when_all_processing_slots_are_busy(self):
        previous = self.signed()
        with self.app._slots, self.app._slots, self.app._slots, self.app._slots:
            with self.assertRaises(MekoError):
                self.app.process(message(yes=False))
        with self.assertRaises(StaleReview):
            self.app.process(previous)
        self.assertFalse(self.app.store.summary()["writes"])

    def overlap(self, *, preview, cancel=False):
        # Pause the original flow immediately before its operator callback.
        # The other tab can act while the first tab is still running.
        entered, resume = Event(), Event()
        base = desk.review_request
        body = message() if preview else self.signed()

        def delay(env, text, reader, *, operator, **kwargs):
            def pause(action):
                entered.set()
                self.assertTrue(resume.wait(10))
                return operator(action)

            return base(env, text, reader, operator=pause, **kwargs)

        with ThreadPoolExecutor(1) as pool, patch.object(desk, "review_request", delay):
            pending = pool.submit(self.app.process, body)
            try:
                self.assertTrue(entered.wait(10))
                if cancel:
                    self.app.cancel_review({"confirm": body["confirm"]})
                else:
                    r = self.app.process(message(yes=False))
                    self.assertFalse(r["metrics"]["writes"] or r.get("proposal"))
            finally:
                resume.set()
            with self.assertRaises(StaleReview):
                pending.result(10)
        self.assertEqual(self.app.store.summary()["writes"], 0)
        self.assertFalse(self.app._reviews._latest)

    def test_slow_preview_does_not_come_back_after_a_new_refusal(self):
        self.overlap(preview=True)

    def test_in_flight_confirmation_can_be_withdrawn(self):
        self.overlap(preview=False)

    def test_in_flight_confirmation_can_be_cancelled(self):
        self.overlap(preview=False, cancel=True)

    def test_newer_offer_cannot_be_replaced_by_a_late_preview(self):
        book = ReviewBook()
        older = book.start("P01", b"a", None)
        current = book.start("P01", b"b", None)
        book.propose(current, "new", "resync")
        with self.assertRaises(StaleReview):
            book.propose(older, "old", "resync")
        book.finish(older)
        self.assertTrue(book.approve(book.start("P01", b"b", "new"), "resync"))

    def test_recheck_expires_between_prediction_and_commit(self):
        book = ReviewBook()
        with patch("relay.reviews.time.monotonic", side_effect=[4, 303.5, 304]):
            book.propose(book.start("R01", b"1", None), "key", "resume")
            pending = book.start("R01", b"1", "key")
            with self.assertRaises(StaleReview):
                book.approve(pending, "resume")

    def test_change_of_action_exhausts_the_review(self):
        book = ReviewBook()
        book.propose(book.start("P01", b"x", None), "key", "resync")
        pending = book.start("P01", b"x", "key")
        with self.assertRaises(StaleReview):
            book.approve(pending, "resume")
        with self.assertRaises(StaleReview):
            book.approve(pending, "resync")
