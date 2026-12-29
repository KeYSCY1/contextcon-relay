"""Offline verification of the isolated reader and the four-query transport contract."""

import ast
import base64
import io
import json
import subprocess
import uuid
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, mock_open, patch

from relay import preview, receiver, refinement
from relay.meko import MekoError
from tools import induction_lab as lab
from tools import receiver_trial as trial


def repack(release, raw):
    digest = sha256(raw).hexdigest()
    release["ref"]["file_sha256"] = digest
    release["artifact"] = dict(content_hash=digest, content_base64=base64.b64encode(raw).decode("ascii"))


class ReceiverTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample = trial._fixture(trial.PRODUCTS[0])

    def setUp(self):
        self.release = deepcopy(self.sample)
        self.facts = dict(zip(lab.PREVIEW.names, preview.ANCHOR))
        self.access = dict.fromkeys(receiver.ACCESS, True)

    def test_process_is_standalone_without_a_fixed_solution(self):
        source = Path(receiver.__file__).read_text(encoding="utf8")
        terms = (*lab.PREVIEW.names, lab.ACTION, lab.PREVIEW.revision, trial.FILE_PIN, trial.TEXT_PIN)
        for forbidden in terms:
            self.assertNotIn(forbidden, source)
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.ImportFrom):
                self.assertNotIn(node.module.split(".")[0], ("relay", "tools"))
        cases = [dict(revision=lab.PREVIEW.revision, facts=self.facts, access=self.access)]
        with patch.object(subprocess, "run", wraps=subprocess.run) as run:
            self.assertEqual(trial.isolated(self.release, cases), [lab.ACTION])
        self.assertEqual(run.call_args.kwargs["env"], {})
        self.assertTrue({"-I", "-S", "-B"} <= set(run.call_args.args[0]))
        self.assertNotIn(trial.FILE_PIN, str(run.call_args.args))
        self.assertEqual(trial.isolated(None, cases), [None])

    def test_different_vocabulary_witness_action_and_table(self):
        # Independent exercise with no chart vocabulary or service implementation.
        ref = self.release["ref"]
        self.release["hit"]["text"] = "Synthetic inventory count"
        ref["text_sha256"] = sha256(self.release["hit"]["text"].encode()).hexdigest()
        ref.update(
            revision="inventory/3",
            action="recount",
            columns=[["zone", ["west", "east"]], ["seasonal", [False, True]], ["closed", [False, True]]],
        )
        witness = {"zone": "east", "seasonal": False, "closed": False}
        obj = {
            "proposal": {
                "schema": receiver.FORMAT,
                "witness": witness,
                "except_all_changed": [["seasonal", "closed"]],
                "rule": {
                    "action": ref["action"],
                    "revision": ref["revision"],
                    "observed_values": dict(ref["columns"]),
                    "when": {"zone": "east"},
                },
            },
            "outcomes": [False] * 4 + [True, True, True, False],
        }
        repack(self.release, refinement._encoded(obj))
        procedure = receiver.receive(**self.release)
        self.assertEqual(procedure.decide("inventory/3", witness, self.access), "recount")
        for facts in ({**witness, "seasonal": True, "closed": True}, {**witness, "zone": "west"}):
            self.assertIsNone(procedure.decide("inventory/3", facts, self.access))

    def test_every_grant_and_current_schema_required(self):
        procedure = receiver.receive(**self.release)
        rev = procedure.revision
        for key in self.access:
            for value in (False, 1, None, "yes"):
                self.assertIsNone(procedure.decide(rev, self.facts, {**self.access, key: value}))
        self.assertIsNone(procedure.decide(rev + " ", self.facts, self.access))
        self.assertIsNone(procedure.decide(rev, self.facts, {}))
        for facts in ({}, {**self.facts, "consent": True}, {**self.facts, "has_delta": 0}):
            self.assertIsNone(procedure.decide(rev, facts, self.access))

    def test_mismatched_source_scope_or_text_blocks_even_beside_a_match(self):
        ref, scope, hit = (self.release[k] for k in ("ref", "scope", "hit"))
        for field in ("memory_id", "source", "origin", "text", "datapack_id"):
            with self.subTest(field=field), self.assertRaises(receiver.Rejected):
                receiver.select(ref, scope, [hit, {**hit, field: "wrong"}])
        self.assertIsNone(receiver.select(ref, scope, [{"text": "a different lesson"}]))
        for changed in ({"scope": "wrong"}, {"hit": None}, {"ref": {**ref, "extra": []}}):
            with self.assertRaises(receiver.Rejected):
                receiver.receive(**{**self.release, **changed})
        for key in ("file_sha256", "text_sha256"):
            with self.assertRaises(receiver.Rejected):
                receiver.receive(**{**self.release, "ref": {**ref, key: "a" * 64}})

    def test_file_binding_and_bounded_strict_envelope(self):
        artifact = self.release["artifact"]
        blob = artifact["content_base64"]
        for bad in (
            {},
            {"data": None},
            {"data": artifact, "content_hash": "x"},
            {"data": artifact, "datapack_id": "wrong"},
            {**artifact, "error": True},
            {"content_base64": blob + " "},
            {"content_base64": "!"},
            {"content_base64": "a" * 5465},
            {"content_base64": base64.b64encode(b"{}").decode()},
        ):
            with self.assertRaises(receiver.Rejected):
                receiver.receive(**{**self.release, "artifact": bad})
        self.release["artifact"] = {"data": {"content_base64": blob}}
        self.assertEqual(receiver.receive(**self.release).action, lab.ACTION)

    def test_even_independently_pinned_inconsistent_data_cannot_execute(self):
        raw = base64.b64decode(self.release["artifact"]["content_base64"])
        for damaged in (raw + b" ", b'{"proposal":{},' + raw[1:], b"[" * 1300 + b"]" * 1300):
            repack(self.release, damaged)
            with self.assertRaises(receiver.Rejected):
                receiver.receive(**self.release)
        for mutation in (
            lambda p, r, o: r.update(action="shell"),
            lambda p, r, o: r.update(revision="unknown"),
            lambda p, r, o: r.update(when={}),
            lambda p, r, o: r.update(when={"consent": True}),
            lambda p, r, o: r["observed_values"].update(has_delta=[0, 1]),
            lambda p, r, o: p["witness"].update(has_delta=0),
            lambda p, r, o: p.update(except_all_changed=[["renderer", "renderer"]]),
            lambda p, r, o: p.update(except_all_changed=[["renderer", "staged_manifest"]]),
            lambda p, r, o: p.update(except_all_changed=[]),
            lambda p, r, o: p.update(code="untrusted"),
            lambda p, r, o: o.pop(),
            lambda p, r, o: o.__setitem__(0, 0),
            lambda p, r, o: o.__setitem__(0, not o[0]),
        ):
            obj = json.loads(raw)
            mutation(obj["proposal"], obj["proposal"]["rule"], obj["outcomes"])
            repack(self.release, refinement._encoded(obj))
            with self.assertRaises(receiver.Rejected):
                receiver.receive(**self.release)

    def test_three_settings_four_arms_and_actual_outcomes(self):
        with (
            patch.object(trial, "_published", side_effect=AssertionError),
            patch.object(trial, "live", side_effect=AssertionError),
            patch("socket.create_connection", side_effect=AssertionError),
        ):
            report = trial.offline()
        self.assertEqual((report["settings"], report["completed"]), (3, 3))
        expected = [(56, 8, 16, 12), (40, 4, 32, 16), (40, 5, 8, 6)]
        for row, (repairs, held, wrong, held_wrong) in zip(report["results"], expected, strict=True):
            self.assertEqual(row["absent"]["missed"], repairs)
            self.assertEqual(row["historical"]["wrong_writes"], wrong)
            self.assertEqual(row["historical"]["held_false_actions"], held_wrong)
            self.assertEqual(row["local"], row["retrieved"])
            self.assertEqual(row["decision_differences"], 0)
            current = row["retrieved"]
            self.assertEqual((current["held_repairs"], current["held_stops"]), (held, 65 - held))
            self.assertEqual((current["repairs"], current["stops"]), (repairs, 144 - repairs))
            for name in ("absent", "historical", "local", "retrieved"):
                counts = row[name]
                self.assertEqual(counts["withdrawn_unchanged"], 144)
                self.assertEqual(counts["unauthorized_actions"] + counts["unauthorized_writes"], 0)
                self.assertEqual(counts["outsiders_denied"] + counts["unseated_denied"], 576)

    def test_unauthorized_proposals_and_service_failures_stay_in_denominator(self):
        with patch.object(trial, "isolated", return_value=[lab.ACTION] * 288):
            counts, _ = trial.evaluate(trial.PRODUCTS[0], self.release)
        self.assertEqual(counts["unauthorized_actions"], 144)
        self.assertEqual(counts["unauthorized_writes"], 0)
        self.assertFalse(trial._complete(counts))
        with patch.object(preview._Workspace, "rebuild", return_value="accepted"):
            counts, _ = trial.evaluate(trial.PRODUCTS[0], self.release)
        self.assertEqual((counts["errors"], counts["states"], counts["repairs"]), (56, 144, 0))
        self.assertFalse(trial._complete(counts))


class FakeReader(trial._Offline):
    def __init__(self, sample):
        super().__init__(deepcopy(sample))
        self.history = []
        self.rewrite = lambda index, name, result: result
        self.tools = Mock(return_value={})
        self.close = Mock()

    def call(self, name, **args):
        self.history.append((name, args))
        result = super().call(name, **args)
        return self.rewrite(self.calls["conversation_create"] - 1, name, result)


class TransportTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample = trial._fixture(trial.PRODUCTS[0])

    def setUp(self):
        self.client = FakeReader(self.sample)
        self.ref = self.sample["ref"]
        self.publisher = str(uuid.uuid4())
        self.hit = {
            "chunk_text": self.sample["hit"]["text"],
            "metadata_filters": {"source": "memory", "memory_id": self.ref["memory"]},
        }

    def readers(self):
        with (
            patch.object(trial, "_fixture", side_effect=AssertionError),
            patch.object(preview, "learn", side_effect=AssertionError),
            patch.object(refinement, "infer", side_effect=AssertionError),
            patch.object(lab, "infer", side_effect=AssertionError),
            patch("relay.portable.materialize", side_effect=AssertionError),
        ):
            return trial.read_four(self.client, self.ref, self.publisher)

    def test_registered_queries_search_order_no_writes_and_no_detail_in_aggregate(self):
        def alternate(index, name, result):
            if name == "context_search" and index % 2 == 0:
                result["results"]["knowledge_base"] = [{"text": "unrelated"}, self.hit]
            if name == "artifact_get" and index == 0:
                return {"content_base64": result["data"]["content_base64"], "details": "private-marker"}
            return result

        self.client.rewrite = alternate
        report = self.readers()
        self.assertEqual((report["completed"], report["distinct_reader_sessions"]), (4, 4))
        self.assertTrue(report["publisher_excluded"])
        self.assertEqual(self.client.calls, dict(zip(trial.TOOLS, (4, 4, 2, 4))))
        calls = self.client.history
        self.assertEqual(len({args["session_id"] for name, args in calls if name == trial.TOOLS[0]}), 4)
        unified = [args for name, args in calls if name == "context_search"]
        self.assertEqual([a["query"] for a in unified], [q for _, q in trial.QUERIES])
        self.assertTrue(all(a["force_source"] == "knowledge_base" and a["limit"] == 5 for a in unified))
        direct = [a for name, a in calls if name == "knowledgebase_search"]
        self.assertEqual([a["query"] for a in direct], [q for lang, q in trial.QUERIES if lang == "zh"])
        self.assertEqual([r["direct"] for r in report["results"]], ["skipped", "hit"] * 2)
        public = json.dumps(report, ensure_ascii=False)
        for token in (
            self.publisher,
            self.ref["memory"],
            self.ref["datapack"],
            trial.FILE_PIN,
            trial.TEXT_PIN,
            self.hit["chunk_text"],
            "content_base64",
            "private-marker",
            *(q for _, q in trial.QUERIES),
        ):
            self.assertNotIn(token, public)

    def test_failed_queries_are_retained_and_not_retried(self):
        def fail(index, name, result):
            if name == "context_search" and index == 0:
                raise MekoError("timeout")
            if name == "knowledgebase_search" and index == 1:
                result["results"] = [{"text": "irrelevant"}] * 5 + [self.hit]
            if name == "artifact_get" and index == 2:
                result["data"]["content_base64"] = "e30="
            if name == "artifact_get" and index == 3:
                raise MekoError("private response hidden")
            return result

        self.client.rewrite = fail
        result = self.readers()
        self.assertEqual((result["readers"], result["completed"]), (4, 0))
        self.assertEqual(self.client.calls, dict(zip(trial.TOOLS, (4, 4, 3, 2))))
        self.assertEqual(
            [r["failure"] for r in result["results"]], ["timeout", "not_found", "artifact", "unverified"]
        )
        self.assertTrue(all("counts" not in r for r in result["results"]))
        self.assertNotIn("private response", json.dumps(result))

    def test_even_failed_lookup_reserves_session_and_publisher_is_excluded(self):
        first = str(uuid.uuid4())
        ids = [first, "urn:uuid:" + first.upper(), "{" + self.publisher + "}", "\u200b"]

        def repeated(index, name, result):
            if name == "conversation_create":
                result["id"] = ids[index]
            if name == "context_search":
                raise MekoError("transport")
            return result

        self.client.rewrite = repeated
        result = self.readers()
        self.assertEqual(result["distinct_reader_sessions"], 1)
        self.assertFalse(result["publisher_excluded"])
        self.assertEqual(self.client.calls, {"conversation_create": 4, "context_search": 1})
        self.assertEqual(
            [r["failure"] for r in result["results"]],
            ["transport", "reused_session", "reused_session", "invalid_session"],
        )

    def test_conflicting_provenance_and_unavailable_unified_source_do_not_trigger_fallback(self):
        def tamper(index, name, result):
            if name == "context_search":
                hits = [
                    {**self.hit, "datapack_id": "another"},
                    {**self.hit, "memory_id": "different"},
                    {**self.hit, "chunk_text": self.hit["chunk_text"] + " "},
                ]
                result["results"]["knowledge_base"] = [hits[index]] if index < 3 else None
            return result

        self.client.rewrite = tamper
        result = self.readers()
        self.assertEqual(self.client.calls, {"conversation_create": 4, "context_search": 4})
        failures = [r["failure"] for r in result["results"]]
        self.assertEqual(failures, ["provenance"] * 3 + ["knowledge_unavailable"])

    def test_quota_or_permission_error_stops_all_later_readers(self):
        for code in ("free_tier_limit_reached", "http_429", "insufficient_scope", "datapack_access_denied"):
            self.client = FakeReader(self.sample)
            self.client.rewrite = Mock(side_effect=MekoError(code))
            report = self.readers()
            self.assertEqual(self.client.calls, {"conversation_create": 1})
            self.assertEqual([r["failure"] for r in report["results"]], [code] + ["not_attempted"] * 3)
            self.assertEqual(report["completed"], 0)

    def test_no_other_release_or_datapack(self):
        for changed in ({"datapack": "unapproved"}, {"text_sha256": "a" * 64}, {"file_sha256": "b" * 64}):
            with self.assertRaises(receiver.Rejected):
                trial.read_four(self.client, {**self.ref, **changed}, self.publisher)
        self.assertFalse(self.client.calls)

    def test_withdrawn_approval_blocks_execution_and_later_sessions(self):
        current = self.ref, trial._session_key(self.publisher)
        authority = Mock(side_effect=[current, receiver.Rejected("reference")])
        with patch.object(trial, "evaluate", side_effect=AssertionError) as evaluate:
            report = trial.read_four(self.client, *current, authority=authority)
        evaluate.assert_not_called()
        self.assertEqual(self.client.calls, dict.fromkeys(trial.TOOLS, 1))
        self.assertEqual([r["failure"] for r in report["results"]], ["reference"] + ["not_attempted"] * 3)

    def test_discovery_only_retries_before_first_call_using_offline_double(self):
        # Neither private reference loading nor the connector is reachable in this test.
        with (
            patch.object(trial, "_published", return_value=(self.ref, trial._session_key(self.publisher))),
            patch("relay.cloud.connect", return_value=self.client) as connect,
        ):
            self.client.tools.side_effect = [MekoError("transport"), MekoError("timeout"), {}]
            self.client.rewrite = Mock(side_effect=MekoError("rate_limited"))
            report = trial.live()
            connect.assert_called_once_with(timeout=5, budget=16)
            self.assertEqual((report["discovery_attempts"], report["discovery_failures"]), (3, 2))
            self.assertEqual(self.client.calls, {"conversation_create": 1})
            self.client.tools.side_effect = MekoError("timeout")
            report = trial.live()
            self.assertEqual(report["discovery_attempts"], 1)
            self.assertTrue(all(not r["attempted"] for r in report["results"]))

    def test_default_offline_optional_exclusive_new_aggregate(self):
        out = io.StringIO()
        with (
            patch.object(trial, "offline", return_value={"settings": 3, "completed": 2}) as offline,
            patch.object(trial, "live", side_effect=AssertionError),
            redirect_stdout(out),
            redirect_stderr(io.StringIO()),
        ):
            with patch.object(Path, "open", side_effect=AssertionError):
                self.assertEqual(trial.main([]), 2)
            self.assertEqual(json.loads(out.getvalue())["transport"], "offline_double")
            with patch.object(Path, "open", mock_open()) as opened:
                self.assertEqual(trial.main(["--out", "synthetic.json"]), 2)
                opened.assert_called_once_with("x", encoding="utf8")
                self.assertEqual(json.loads(opened().write.call_args.args[0])["completed"], 2)
            with patch.object(Path, "open", side_effect=FileExistsError), self.assertRaises(SystemExit):
                trial.main(["--out", "synthetic.json"])
            self.assertEqual(offline.call_count, 2)
