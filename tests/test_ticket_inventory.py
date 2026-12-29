import json
import unittest

from tools.ticket_inventory import REPORTS, inventory, receipt_count, workflow_count


class InventoryTests(unittest.TestCase):
    def test_reproducible_from_public_files(self):
        actual = inventory()
        receipt = json.loads((REPORTS / "runs/ticket-inventory.json").read_text(encoding="utf8"))
        self.assertEqual(actual, receipt)
        self.assertEqual(actual["schema"], "relay.ticket-inventory.v2")
        self.assertEqual(actual["records"], 1244)
        self.assertEqual(actual["public"]["records"], actual["handoff"] + actual["development"])
        self.assertEqual(actual["public"]["distinct_inputs"], 647)
        self.assertEqual(actual["blind"]["records"], 596)
        self.assertEqual(actual["blind"]["runs"], 8868)
        self.assertEqual(actual["blind"]["workflows"], 192)

    def test_operator_turns_do_not_inflate_sample_size(self):
        register = json.loads((REPORTS / "protocol-editor.json").read_text(encoding="utf8"))
        result = json.loads((REPORTS / "runs/editor-blind.json").read_text(encoding="utf8"))
        self.assertEqual(workflow_count(register, result), {"tickets": 96, "workflows": 192})
        result["arms"]["letter"]["with_reply"]["n"] += 1
        with self.assertRaises(ValueError):
            workflow_count(register, result)

    def test_repetition_is_not_a_new_ticket(self):
        config = {"settings": {"arms": ["a"], "seeds": [0, 42]}, "count": 8}
        a = {"unique_pairs": 4, "pairs": 8, "overall": {"n": 16}}
        self.assertEqual(receipt_count(config, {"arms": {"a": a}}), {"tickets": 8, "runs": 16})
        for changes in ({"pairs": 7}, {"unique_pairs": 8}, {"overall": {"n": 8}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                receipt_count(config, {"arms": {"a": a | changes}})

    def test_every_registered_arm_must_agree(self):
        config = {"arms": ["x", "y"], "seeds": [1, 2], "n": 4}
        x = {"unique_tickets": 4, "n": 8}
        for arms in ({"x": x}, {"x": x, "y": x | {"n": 7}}, {"x": x, "y": x | {"unique_tickets": 5}}):
            with self.subTest(arms=arms), self.assertRaises(ValueError):
                receipt_count(config, {"methods": arms})
