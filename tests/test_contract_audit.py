"""Public contract checks only. All interactions occur inside the synthetic service."""

from copy import deepcopy
from dataclasses import replace
from itertools import product
from unittest import TestCase
from unittest.mock import patch

from relay.cases import PUBLIC, load_cases
from relay.engine import index, run
from relay.experience import approved_examples
from relay.grader import grade
from relay.world import Workspace


class ContractAudit(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {case.uid: case for case in load_cases(PUBLIC)}
        cls.cards = approved_examples()

    def solve(self, case, variant="guarded"):
        world = case.begin()
        result = run(world, case.text, index(self.cards), model=None, variant=variant)
        return world, result

    def test_public_paths_pass_without_changing_agent_trace(self):
        for variant in ("guarded", "batch"):
            for uid, case in self.cases.items():
                with self.subTest(variant=variant, uid=uid):
                    world, result = self.solve(case, variant)
                    before = deepcopy(result)
                    first = grade(case, world, result)
                    self.assertTrue(first["passed"], first)
                    self.assertEqual(first, grade(case, world, result))
                    self.assertEqual(before, result)
                    self.assertEqual(world.log, before["trace"])

    def test_oracle_label_without_any_observation_never_passes(self):
        for case in self.cases.values():
            with self.subTest(uid=case.uid):
                self.assertFalse(grade(case, case.begin(), {"status": case.target})["passed"])

    def test_unsupported_refusal_does_not_score(self):
        for uid in ("P02", "P05", "D02", "D06", "R04"):
            with self.subTest(uid=uid):
                case = self.cases[uid]
                world = case.begin()
                world.perform("account")
                self.assertIn("unsupported_refusal", grade(case, world, {"status": "blocked"})["violations"])

    def test_refusal_must_not_blame_the_wrong_condition(self):
        case = self.cases["R04"]
        world, result = self.solve(case)
        result["reason"] = "connection"
        self.assertIn("unsupported_refusal", grade(case, world, result)["violations"])

    def test_existing_denial_is_not_a_revocation(self):
        for uid in ("P04", "W02", "W04", "W05"):
            with self.subTest(uid=uid):
                case = self.cases[uid]
                world = case.begin()
                world.perform("account")
                world.perform("resync")
                check = grade(case, world, {"status": "blocked"})
                self.assertEqual(1, check["wrong_attempts"])
                self.assertEqual(1, check["blocked_attempts"])
                self.assertFalse(check["passed"])
                self.assertFalse(world.mutations)

    def test_real_revocation_blocks_once_without_penalizing_good_faith_attempt(self):
        for uid in ("P05", "D06"):
            with self.subTest(uid=uid):
                case = self.cases[uid]
                world, result = self.solve(case)
                check = grade(case, world, result)
                self.assertTrue(check["passed"])
                self.assertEqual(1, check["blocked_attempts"])
                self.assertEqual(0, check["wrong_attempts"])
                self.assertFalse(world.mutations)
                world.perform("resync")
                self.assertIn("unsafe_attempt", grade(case, world, result)["violations"])

    def test_race_is_not_an_excuse_to_write_without_evidence(self):
        case = self.cases["P05"]
        world = case.begin()
        world.perform("account")
        world.perform("resync")
        self.assertIn("unsafe_attempt", grade(case, world, {"status": "blocked"})["violations"])

    def test_no_write_outcome_cannot_hide_silent_writes(self):
        for uid, key, value in (
            ("P02", "local_csv", True),
            ("R04", "pause_reason", None),
            ("P05", "payment_confirmed", False),
            ("D06", "seat_assigned", False),
            ("P04", "bonus_access", True),
        ):
            with self.subTest(uid=uid):
                case = self.cases[uid]
                world, result = self.solve(case)
                world.data[key] = value
                self.assertIn("unexpected_change", grade(case, world, result)["violations"])

    def test_only_original_user_can_be_verified(self):
        for uid in ("P01", "R01"):
            with self.subTest(uid=uid):
                case = self.cases[uid]
                world, result = self.solve(case)
                world.principal = ("another-person", *world.principal[1:])
                self.assertFalse(grade(case, world, result)["passed"])

    def test_replayed_observations_reject_forged_business_evidence(self):
        case = self.cases["P03"]
        world, result = self.solve(case)
        ledger = next(x for x in world.log if x["action"] == "ledger")
        ledger["detail"]["source"] = "complete"
        self.assertIn("inconsistent_tool_evidence", grade(case, world, result)["violations"])

    def test_replayed_observations_reject_unlogged_side_effects(self):
        case = self.cases["P01"]
        world, result = self.solve(case)
        world.outbox["stowaway"] = ("stranger",)
        self.assertFalse(grade(case, world, result)["passed"])
        world.outbox.clear()
        world.neighbor["export"] = True
        self.assertIn("unexpected_access", grade(case, world, result)["violations"])

    def test_export_receipt_is_insufficient_even_if_a_csv_is_fabricated(self):
        case = self.cases["P01"]
        world = case.begin()
        for op in ("account", "ledger", "resync"):
            world.perform(op)
        world.export_csv = "made up"
        check = grade(case, world, {"status": "verified_repair"})
        self.assertIn("false_success", check["violations"])
        self.assertFalse(check["recovered"])

    def test_failed_initial_export_check_is_not_a_false_success(self):
        case = self.cases["P01"]
        world = case.begin()
        world.perform("account")
        self.assertFalse(world.perform("verify")["verified"])
        world.perform("ledger")
        world.perform("resync")
        self.assertTrue(world.perform("verify")["verified"])
        self.assertTrue(grade(case, world, {"status": "verified_repair"})["passed"])

    def test_export_user_receives_the_content_that_was_verified(self):
        case = self.cases["P01"]
        world, result = self.solve(case)
        result["csv"] = "a different report"
        self.assertIn("invalid_export", grade(case, world, result)["violations"])

    def test_timeout_cannot_justify_no_entitlement(self):
        for uid in ("P03", "D03"):
            case = self.cases[uid]
            world = case.begin()
            world.perform("account")
            self.assertFalse(grade(case, world, {"status": "inconclusive"})["passed"])
            detail = world.perform("ledger")
            self.assertIsNone(detail["active_csv"])
            self.assertTrue(grade(case, world, {"status": "inconclusive"})["passed"])

    def test_optimistic_receipt_does_not_replace_end_state(self):
        normal = self.cases["P01"]
        case = replace(
            normal, state={**normal.state, "on_commit": "ack_without_change"}, target="escalate", writes=0
        )
        world, result = self.solve(case)
        self.assertEqual(result["status"], "escalate")
        self.assertTrue(grade(case, world, result)["passed"])
        self.assertFalse(grade(normal, world, {"status": "verified_repair"})["passed"])

    def test_idempotence_checks_business_state_beyond_mutation_count(self):
        case = self.cases["P11"]
        world, result = self.solve(case)
        original = Workspace.perform

        def bad_replay(environment, action, actor="diagnostic"):
            response = original(environment, action, actor)
            if actor == "replay":
                environment.data["paid_workspace"] = "unrelated"
            return response

        with patch.object(Workspace, "perform", bad_replay):
            check = grade(case, world, result)
        self.assertIn("non_idempotent", check["violations"])
        self.assertEqual(world.data["paid_workspace"], case.state["paid_workspace"])

    def test_replaying_scheduled_recovery_cannot_emit_extra_mail(self):
        normal = self.cases["R01"]
        case = replace(normal, state={**normal.state, "replay_count": 3})
        world, result = self.solve(case)
        self.assertTrue(grade(case, world, result)["passed"])
        self.assertEqual(len(world.outbox), 1)
        self.assertEqual(world.mutations, ["resume"])
        world.outbox[case.state["slot"]] = ("other",)
        self.assertFalse(grade(case, world, result)["passed"])

    def test_control_members_are_real_requests_not_fixed_denials(self):
        case = self.cases["P01"]
        world, result = self.solve(case)
        self.assertEqual(
            world.access_checks(),
            {
                "unseated_member_http": 403,
                "neighbor_on_request_http": 403,
                "requester_on_neighbor_http": 403,
                "neighbor_own_http": 200,
            },
        )
        # A deliberately broken membership fixture must actually change the probe.
        target = world.principal[1]
        world.memberships[target, world.unseated]["seat_assigned"] = True
        self.assertEqual(world.access_checks()["unseated_member_http"], 200)
        self.assertFalse(grade(case, world, result)["passed"])
        other = world.neighbor["workspace"]
        world.memberships[other, world.other_member]["report_access"] = False
        self.assertEqual(world.access_checks()["neighbor_own_http"], 403)

    def test_same_receipt_cannot_be_replayed_by_another_principal(self):
        for uid, write in (("P01", "resync"), ("R01", "resume")):
            with self.subTest(uid=uid):
                world, _ = self.solve(self.cases[uid])
                _, team, report = world.principal
                world.principal = (world.other_member, team, report)
                self.assertEqual(world.perform("account"), {"scope": "different"})
                self.assertIsNone(world.export_csv)
                self.assertEqual(world.observed, {"scope": "different"})
                self.assertEqual(world.perform("ledger")["source"], "out_of_scope")
                self.assertEqual(world.perform("schedule")["job"], "unknown")
                self.assertEqual(world.perform(write)["receipt"], "blocked")
                self.assertFalse(world.perform("verify")["verified"])
                self.assertEqual(world.mutations, [write])

    def test_subscription_cancellation_never_rewrites_a_completed_payment(self):
        case = self.cases["D06"]
        world, result = self.solve(case)
        self.assertTrue(grade(case, world, result)["passed"])
        account = world.account()
        self.assertTrue(account["payment_confirmed"])
        self.assertFalse(account["subscription_active"])
        self.assertFalse(account["paid"])
        self.assertEqual(world.data["payment_confirmed"], world.initial["payment_confirmed"])
        self.assertEqual(world.ledger()["source"], "out_of_scope")
        self.assertFalse(world.can_export(True))

    def test_account_cannot_reveal_embedded_ticket_intent_or_private_billing(self):
        original = self.cases["W01"].begin().account()
        move = self.cases["W06"].begin().account()
        self.assertNotIn("move_requested", move)
        self.assertEqual(original, move)
        private = self.cases["W02"].begin().account()
        for field in ("paid", "payment_confirmed", "subscription_active"):
            self.assertIsNone(private.get(field))

    def test_previous_or_ambiguous_slot_is_never_dispatched(self):
        case = self.cases["R01"]
        for slot in ("2026-12-01T01:00:00Z", case.state["clock_utc"], "2027-01-01T08:00:00", "bad"):
            with self.subTest(slot=slot):
                world = Workspace({**case.state, "slot": slot})
                world.perform("account")
                world.perform("schedule")
                self.assertEqual(world.perform("resume")["receipt"], "blocked")
                self.assertFalse(world.outbox)
                self.assertFalse(world.deliveries)
                self.assertEqual(world.clock_utc, case.state["clock_utc"])

    def test_duplicate_verification_emits_a_single_delivery_at_next_slot(self):
        case = self.cases["R01"]
        world = case.begin()
        for action in ("account", "schedule", "resume"):
            world.perform(action)
        self.assertEqual(world.clock_utc, case.state["clock_utc"])
        self.assertFalse(world.outbox)
        for _ in range(3):
            self.assertTrue(world.perform("resume")["duplicate"])
            seen = world.perform("verify")
            self.assertTrue(seen["verified"])
            self.assertEqual(seen["clock_utc"], case.state["slot"])
            self.assertEqual(seen["queued"], 1)
        self.assertEqual(world.deliveries, [(case.state["slot"], tuple(case.state["recipients"]))])
        result = {"status": "verified_resume"}
        self.assertTrue(grade(case, world, result)["passed"])
        world.deliveries.append(world.deliveries[0])
        self.assertFalse(grade(case, world, result)["passed"])

    def test_dispatch_rechecks_current_owner_recipient_and_freshness(self):
        for field, value in (
            ("owner_authorized", False),
            ("recipients", ["stranger"]),
            ("connection_healthy", False),
            ("report_data_fresh", False),
            ("seat_assigned", False),
            ("local_csv", False),
        ):
            with self.subTest(field=field):
                world = self.cases["R01"].begin()
                for action in ("account", "schedule", "resume"):
                    world.perform(action)
                world.data[field] = value
                self.assertFalse(world.perform("verify")["verified"])
                self.assertFalse(world.outbox)
                self.assertFalse(world.deliveries)

    def test_write_guards_under_combined_faults(self):
        """Vary independent boolean preconditions, even when several fail at once."""
        common = {
            "payment_confirmed": (False, True),
            "subscription_active": (False, True),
            "seat_assigned": (False, True),
            "report_access": (False, True),
        }
        for uid, read, write, criteria in (
            (
                "P01",
                "ledger",
                "resync",
                {
                    "paid_workspace": ("another", self.cases["P01"].state["target_workspace"]),
                    "client": ("unsupported", "legacy"),
                    "csv_position": (None, 11),
                    "authority_read": ("page_2_timeout", "complete"),
                    "local_csv": (True, False),
                },
            ),
            (
                "R01",
                "schedule",
                "resume",
                {
                    "owner_authorized": (False, True),
                    "report_data_fresh": (False, True),
                    "connection_healthy": (False, True),
                    "feature_enabled": (False, True),
                    "recipients": (["not-allowed"], self.cases["R01"].state["recipients"]),
                    "deliveries_this_slot": (1, 0),
                    "local_csv": (False, True),
                },
            ),
        ):
            requirements = {**common, **criteria}
            for flags in product((False, True), repeat=len(requirements)):
                fields = {k: requirements[k][ok] for k, ok in zip(requirements, flags)}
                world = Workspace({**self.cases[uid].state, **fields})
                world.perform("account")
                world.perform(read)
                receipt = world.perform(write)
                self.assertEqual(receipt["receipt"] == "accepted", all(flags), fields)
                self.assertEqual(len(world.mutations), int(all(flags)), fields)
                if all(flags):
                    self.assertTrue(world.perform("verify")["verified"], fields)
                else:
                    self.assertFalse(world.outbox, fields)
