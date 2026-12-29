"""Trusted application boundary for the interactive, synthetic support desk."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import replace
from functools import lru_cache
from http.client import HTTPConnection, HTTPException
from threading import BoundedSemaphore, Lock

from .cases import ROOT
from .cloud import CloudSession, connect, load_registry, read_snapshot
from .controls import skip_search
from .demo import memory_lesson, story, story_list
from .engine import Matches, index
from .experience import LESSONS, approved_examples, teach, validate
from .feedback import summarize as feedback
from .followup import offer, review_request
from .intake import run
from .ledger import Store
from .meko import MekoError
from .model import Model
from .reviews import ReviewBook


def model_online() -> bool:
    if not (ROOT / ".local/model.key").is_file():
        return False
    conn = HTTPConnection("127.0.0.1", 18431, timeout=1.2)
    try:
        conn.request("GET", "/health")
        reply = conn.getresponse()
        return reply.status == 200 and json.loads(reply.read(8192)).get("status") == "ok"
    except (OSError, HTTPException, ValueError, AttributeError):
        return False
    finally:
        conn.close()


@lru_cache(maxsize=1)
def lessons():
    return [memory_lesson(key) for key in LESSONS]


@lru_cache(maxsize=1)
def offline_cards():
    return approved_examples()


def review(data: dict):
    """Review a subset of guard predicates in an isolated test lab, never in production."""
    key, remove = data.get("id"), data.get("remove")
    if not isinstance(key, str) or key not in LESSONS or not isinstance(remove, list):
        raise ValueError("invalid_lesson")
    original, _ = teach(LESSONS[key])
    if any(not isinstance(k, str) or k not in dict(original.when) for k in remove):
        raise ValueError("invalid_conditions")
    when = tuple((k, v) for k, v in original.when if k not in remove)
    if not when:
        raise ValueError("empty_rule")
    candidate = replace(original, when=when)
    report = validate(candidate)
    return {
        **report,
        "original": candidate.digest == original.digest,
        "approved": candidate.digest == original.digest and report["passed"],
    }


def reports() -> dict:
    src = ROOT / "docs/agents/runs"
    files = {
        "tickets": "ticket-inventory",
        "workflow_snapshot": "workflow-snapshot",
        "receiver_live": "receiver-live",
        "receiver_offline": "receiver-offline",
        "editor": "editor-blind",
        "dev": "dev-07",
        "cloud": "cloud-01",
        "pairs": "pairs",
        "holdout": "holdout",
        "stress": "stress-v4",
        "field": "field-02",
        "field_before": "field-01",
        "paired_live": "pairs-cloud",
        "controls": "controls",
        "development": "dev-v2",
        "holdout_v2": "holdout-v2",
        "consent": "consent-v1",
        "intake": "intake-v2",
        "handoff_one": "handoff-01",
        "handoff_two": "handoff-02",
        "handoff_three": "handoff-03",
        "paired_live_v2": "pairs-cloud-v2",
        "pairs_v2": "pairs-03",
        "controls_v2": "controls-v2",
        "preview_transfer": "preview-transfer-01",
        "preview_transfer_v2": "preview-transfer-02",
        "consent_v2": "consent-v2",
        "shift_models": "shift-models",
        "shift_live": "shift-live",
        "shift_rules": "shift-rules",
        "history_plain": "precedents-01",
        "history_verified": "precedents-02",
    }
    return {
        k: json.loads((src / (v + ".json")).read_text(encoding="utf-8"))
        for k, v in files.items()
        if (src / (v + ".json")).exists()
    }


class Desk:
    def __init__(self, store: Store, *, cloud=True, max_live=0, client_factory=connect):
        self.client_factory = client_factory
        self.store = store
        self.cloud = cloud
        self._live_budget = max_live
        self._gate = Lock()
        self._slots = BoundedSemaphore(4)
        self._reviews = ReviewBook()

    def _sources(self):
        config = {"snapshot": None, "live": False, "remaining": self._live_budget}
        if self.cloud:
            try:
                m = connect(budget=0)
                from .portable import enabled as has_preview

                config["preview"] = self._live_budget > 0 and has_preview(m)
                config["live"] = self._live_budget > 0 and bool(load_registry(m))
                cards, timestamp = read_snapshot(m)
                config["snapshot"] = {"synced": timestamp, "digests": [c.digest for c in cards]}
            except (OSError, MekoError, KeyError, TypeError, ValueError):
                pass
        return config

    def menu(self):
        example = ROOT / "docs/agents/runs/recording.json"
        return {
            "stories": story_list(),
            "lessons": lessons(),
            "source": self._sources(),
            "model": model_online(),
            "store": self.store.backend,
            "example": json.loads(example.read_text(encoding="utf-8")) if example.is_file() else None,
        }

    def history(self):
        return {
            "summary": self.store.summary(),
            "recent": self.store.recent(40),
            "feedback": feedback(self.store),
        }

    def _reserve(self, count=1):
        with self._gate:
            if not self.cloud or self._live_budget < count:
                raise MekoError("live_limit")
            self._live_budget -= count

    def teach_live(self, body):
        from .transfer import perform_transfer
        from .workshop import handoff

        use_model = body.get("model", False)
        if not body.get("approve") or type(use_model) is not bool:
            raise ValueError("review_required")

        def reviewed(repeat, negative, lang, digest):
            if not self._slots.acquire(blocking=False):
                raise MekoError("busy")
            try:
                self._reserve(2)
                client = self.client_factory(timeout=7, budget=16)
                try:
                    transfer = perform_transfer(client, repeat, negative, lang, digest, use_model=use_model)
                    return {**transfer, "remaining": self._live_budget}
                finally:
                    client.close()
            finally:
                self._slots.release()

        return handoff({k: v for k, v in body.items() if k != "model"}, on_review=reviewed)

    def preview_live(self, body):
        from . import portable

        if (
            not isinstance(body, dict)
            or set(body) != {"approve", "lang"}
            or body["approve"] != portable.PACKAGE
            or body["lang"] not in ("en", "zh")
        ):
            raise ValueError("invalid_preview_approval")
        if not self.cloud:
            raise MekoError("offline")
        if not self._slots.acquire(blocking=False):
            raise MekoError("busy")
        try:
            client = self.client_factory(timeout=10, budget=4)
            try:
                if not portable.enabled(client):
                    raise MekoError("missing_preview_reference")
                self._reserve()
                result = portable.live_transfer(client, lang=body["lang"])
                return {**result, "remaining": self._live_budget}
            finally:
                client.close()
        finally:
            self._slots.release()

    def cancel_review(self, body: dict):
        """Consume a local pending operation without running it. Never disclose membership."""
        if not isinstance(body, dict) or set(body) != {"confirm"}:
            raise ValueError("invalid_cancellation")
        ref = body["confirm"]
        if not isinstance(ref, str) or len(ref) != 32 or any(c not in "0123456789abcdef" for c in ref):
            raise ValueError("invalid_cancellation")
        self._reviews.cancel(ref)
        return {"cancelled": True}

    def process(self, body: dict):
        if set(body) - {
            "id",
            "text",
            "lang",
            "change",
            "backend",
            "mode",
            "model",
            "omit",
            "broad",
            "confirm",
        }:
            raise ValueError("unknown_option")
        for name in ("id", "text", "lang", "change", "backend", "mode"):
            if not isinstance(body.get(name, ""), str):
                raise ValueError("invalid_input")
        topic = body.get("text", "")
        if len(topic) > 600 or any(ord(ch) < 32 and ch not in "\t\n\r" for ch in topic):
            raise ValueError("invalid_message")
        mode = body.get("mode", "guarded")
        source = body.get("backend", "local")
        use_model = body.get("model", False)
        broad = body.get("broad", True)
        if (
            type(use_model) is not bool
            or type(broad) is not bool
            or mode not in ("guarded", "baseline", "compact")
        ):
            raise ValueError("invalid_mode")
        if source not in ("local", "snapshot", "meko"):
            raise ValueError("invalid_backend")
        hidden = body.get("omit", [])
        if not isinstance(hidden, list) or any(not isinstance(x, str) or x not in LESSONS for x in hidden):
            raise ValueError("invalid_filter")
        if source == "meko" and (topic.strip() or mode == "baseline"):
            raise ValueError("cloud_requires_synthetic_story")
        if source != "local" and not self.cloud:
            raise MekoError("offline")
        case = story(body.get("id", ""), topic, body.get("lang", "en"), body.get("change", "original"))
        env = case.begin()
        confirm = body.get("confirm")
        if "confirm" in body and (not topic.strip() or type(confirm) is not str or len(confirm) != 32):
            raise ValueError("review_not_applicable")
        edit = None
        proposal = None
        if topic.strip():
            sig = hashlib.sha256(
                json.dumps(
                    [{k: v for k, v in body.items() if k != "confirm"}, case.state],
                    sort_keys=True,
                    allow_nan=False,
                ).encode()
            ).digest()
            edit = self._reviews.start(case.uid, sig, confirm)

        if not self._slots.acquire(blocking=False):
            if edit:
                self._reviews.finish(edit)
            raise MekoError("busy")

        def confirm_action(action):
            nonlocal proposal
            if edit and self._reviews.approve(edit, action):
                return True
            proposal = action
            return False

        live, client = None, None
        try:
            before = 200 if env.can_export(True) else 403
            model = Model() if use_model else None
            source = "local" if mode == "baseline" else source
            if source == "meko":
                client = self.client_factory(timeout=6, budget=5)
                live = CloudSession(client, agent="relay-desk", broad=broad)
                if not live.registry:
                    raise MekoError("empty_registry")
                self._reserve()
                finder = live
            elif source == "snapshot":
                client = connect(budget=0)
                cards, _ = read_snapshot(client)
                finder = index(cards)
            else:
                finder = index([] if mode == "baseline" else offline_cards())

            def search(q):
                found = finder(q)
                kept = [c for c in found.cards if c.key not in hidden]
                evidence = {
                    k: v
                    for k, v in found.evidence.items()
                    if k
                    in (
                        "method",
                        "discarded",
                        "context_matches",
                        "context_discarded",
                        "hits",
                        "band",
                        "reason",
                    )
                }
                if evidence.get("band") not in ("low", "mid", "medium", "high"):
                    evidence.pop("band", None)
                return Matches(
                    kept,
                    {
                        **evidence,
                        "backend": source,
                        "hidden": [c.key for c in found.cards if c.key in hidden],
                    },
                )

            policy = {"baseline": "sop", "guarded": "guarded", "compact": "compact"}[mode]
            reader = skip_search if mode == "baseline" else search
            # Original presets reproduce the V2 benchmark. Every edited ticket
            # still requires a distinct operator check, independent of the reader.
            explicit = bool(topic.strip()) and use_model
            runner = review_request if topic.strip() else run
            result = runner(
                env,
                case.text,
                reader,
                model=model,
                variant=policy,
                operator=confirm_action if topic.strip() else None,
            )
            if live:
                try:
                    result["logging"] = live.log(result)
                except MekoError as err:
                    result["logging"] = {"error": err.code}
            run_id = uuid.uuid4().hex
            result.update(
                {
                    "id": case.uid,
                    "run_id": run_id,
                    "mode": mode,
                    "reader": "v3" if explicit else ("v2" if use_model else "rules"),
                    "backend": source,
                    "before": before,
                    "remaining": self._live_budget,
                }
            )
            self.store.record(run_id, "CUSTOM" if topic.strip() else case.uid, mode, result)
            if edit and proposal and result["reason"] == "confirm_action":
                self._reviews.propose(edit, run_id, proposal)
                result["proposal"] = proposal
            elif topic.strip():
                reply = offer(result, topic, body.get("lang", "en"))
                if reply:
                    result["followup"] = reply
            return result
        finally:
            if edit:
                self._reviews.finish(edit)
            self._slots.release()
            if client:
                client.close()
