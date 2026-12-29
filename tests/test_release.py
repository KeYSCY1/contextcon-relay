"""Value-level checks on the cross-agent review artifact. No live test identity."""

import json
from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock

from relay.cases import ROOT
from relay.meko import MekoError
from relay.release import checksum, encoded, local_report, remote_check


class ReviewProof(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = local_report()
        cls.data = encoded(cls.report)
        cls.digest = checksum(cls.data)
        cls.registry = {x["procedure"]: x["revision"] for x in cls.report["procedures"]}

    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "receipt.json"
        self.client = MagicMock(datapack_id="synthetic")
        self.client.conversation.side_effect = ["writer", "reader"]
        self.ok = {"content_hash": self.digest, "content_base64": b64encode(self.data).decode()}

    def test_stored_measurement_is_reproducible_without_credentials(self):
        info = json.loads((ROOT / "docs/agents/runs/release.json").read_text(encoding="utf-8"))
        self.assertEqual(info["report"], self.report)
        self.assertEqual(info["meko"]["digest"], self.digest)
        self.assertEqual(info["meko"]["bytes"], len(self.data))
        self.assertEqual(sum(r["checked"] for r in self.report["procedures"]), 52)

    def test_different_agents_get_identical_bytes(self):
        self.client.call.side_effect = [{"data": {"content_hash": self.digest}}, self.ok]
        public = remote_check(
            self.client, self.report, upload=True, receipt=self.path, registry=self.registry
        )
        self.assertTrue(self.path.is_file())
        self.assertEqual(public["digest"], self.digest)
        self.assertNotIn("datapack", public)
        first, second = self.client.call.call_args_list
        self.assertEqual(first.args, ("artifact_put",))
        self.assertEqual(first.kwargs["content_base64"], self.ok["content_base64"])
        self.assertEqual(second.args, ("artifact_get",))
        self.assertNotEqual(first.kwargs["agent_id"], second.kwargs["agent_id"])
        self.assertNotEqual(first.kwargs["conversation_id"], second.kwargs["conversation_id"])

    def test_an_arbitrary_report_cannot_be_uploaded(self):
        with self.assertRaisesRegex(MekoError, "release_mismatch"):
            remote_check(
                self.client,
                {**self.report, "arbitrary": "bad"},
                upload=True,
                receipt=self.path,
                registry=self.registry,
            )
        self.client.conversation.assert_not_called()

    def test_malformed_file_does_not_produce_proof(self):
        self.client.call.return_value = {"content_hash": self.digest, "content_base64": "not-base64"}
        with self.assertRaisesRegex(MekoError, "artifact_mismatch"):
            remote_check(self.client, self.report, receipt=self.path, registry=self.registry)
        self.assertFalse(self.path.exists())

    def test_a_failed_put_is_not_retried(self):
        self.client.call.side_effect = MekoError("timeout")
        with self.assertRaisesRegex(MekoError, "timeout"):
            remote_check(self.client, self.report, upload=True, receipt=self.path, registry=self.registry)
        self.client.call.assert_called_once()
        self.assertFalse(self.path.exists())
