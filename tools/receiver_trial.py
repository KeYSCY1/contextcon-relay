"""Rehearse three synthetic transfers offline. --live reads only the fourth approved release."""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import uuid
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from relay import preview, receiver, refinement
from relay.meko import MekoError, _hit, _knowledge_rows
from tools import induction_lab as lab

TEXT_PIN = "c98306f163b9f0afab2a24a0554605f86924521638b1cbc74c20fb100f01fed6"
FILE_PIN = "81cc99eed455c2775e78b538faad06d80bcc7929f136f04cf71b30de0f24fa2b"
PRODUCTS = (
    preview._Rollout(("staged_manifest",), "triple"),
    preview._Rollout(("has_delta",), "pair"),
    preview._Rollout(("compression",), "triple"),
)
QUERIES = (
    ("en", "My monthly orders chart is blank in the report preview."),
    ("zh", "订单报表的月度图表预览一片空白。"),
    ("en", "I can open the report, but the graph of orders by month has disappeared."),
    ("zh", "报表可以打开，可是看不到每个月的订单走势图了。"),
)
TOOLS = ("conversation_create", "context_search", "knowledgebase_search", "artifact_get")
FITTED, HELD = map(frozenset, refinement.partition(preview.ANCHOR))
BLOCKING = {
    "free_tier_limit_reached",
    "pat_rate_limited",
    "rate_limited",
    "limit_reached",
    "budget_exhausted",
    "read_only_access",
    "forbidden",
    "insufficient_scope",
    "agent_id_mismatch",
    "datapack_access_denied",
    "datapack_mismatch",
    "http_401",
    "http_402",
    "http_403",
    "http_429",
    "tool_error",
}
ERRORS = BLOCKING | {
    "reference",
    "provenance",
    "artifact",
    "evidence",
    "schema",
    "batch",
    "isolation",
    "not_found",
    "invalid_session",
    "reused_session",
    "knowledge_unavailable",
    "missing_config",
    "invalid_config",
    "timeout",
    "transport",
    "stream_timeout",
    "tool_unavailable",
    "execution",
    "tool_validation",
    "env_file_error",
}


def _failure(exc):
    code = exc.code if isinstance(exc, MekoError) else None
    if isinstance(exc, receiver.Rejected):
        code = str(exc)
    return code if type(code) is str and code in ERRORS else "unverified"


def _reference(scope, memory, text_pin=TEXT_PIN, file_pin=FILE_PIN):
    ref = dict(
        datapack=scope,
        memory=memory,
        text_sha256=text_pin,
        file_sha256=file_pin,
        revision=lab.PREVIEW.revision,
        action=lab.ACTION,
        columns=[[k, list(v)] for k, v in lab.PREVIEW.columns],
    )
    receiver.validate_reference(ref, scope)
    return ref


def _session_key(value):
    text = value.strip().casefold() if type(value) is str else ""
    if not text or not text.isprintable() or len(text) > 256:
        raise receiver.Rejected("invalid_session")
    try:
        return uuid.UUID(text).hex
    except ValueError:
        return text


def _published():
    """Called exclusively by the explicit live adapter. Private references stay in memory."""

    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise receiver.Rejected("reference")
        return data

    path = Path(__file__).resolve().parents[1] / ".local" / "preview-sharing" / "published.json"
    try:
        data = json.loads(path.read_text(encoding="utf8"), object_pairs_hook=unique)
        if (
            type(data) is dict
            and data.keys() == {"schema", "digest", "datapack", "memory", "conversation"}
            and data["schema"] == "relay.preview.review.v1"
            and data["digest"] == FILE_PIN
        ):
            return _reference(data["datapack"], data["memory"]), _session_key(data["conversation"])
    except (OSError, ValueError, RecursionError):
        pass
    raise receiver.Rejected("reference")


def isolated(release, cases):
    """No inherited credentials, project imports, site hooks or command-line payload."""
    data = json.dumps({"release": release, "cases": cases}, allow_nan=False).encode("ascii")
    if len(data) > 512 * 1024:
        raise receiver.Rejected("batch")
    try:
        worker = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(Path(receiver.__file__).resolve())],
            env={},
            input=data,
            capture_output=True,
            timeout=15,
            check=False,
        )
        result = json.loads(worker.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise receiver.Rejected("isolation") from None
    if worker.returncode or result.get("isolated") is not True:
        reason = result.get("failure")
        raise receiver.Rejected(reason if reason in ERRORS else "isolation")
    decisions = result.get("decisions")
    if (
        type(decisions) is not list
        or len(decisions) != len(cases)
        or any(d not in (None, lab.ACTION) for d in decisions)
    ):
        raise receiver.Rejected("batch")
    return decisions


def _score(work, proposal, needed, consent, held, counts):
    """Read the product after execution. The service can accept an ineffective write."""
    requested = proposal is not None
    allowed = consent and work.access(work.customer).allowed()
    counts["proposals"] += int(requested)
    counts["unauthorized_actions"] += int(requested and not allowed)
    accepted = False
    try:
        if requested and allowed:
            accepted = work.rebuild(work.customer) == "accepted"
    finally:
        counts["writes"] += work.writes
        counts["unauthorized_writes"] += work.writes if not allowed else 0
        counts["wrong_writes"] += work.writes if not (needed and consent) else 0
        counts["outsiders_denied"] += int(work.read("outsider") == (403, ()))
        counts["unseated_denied"] += int(work.read("unseated") == (403, ()))
    proof = work.evidence(verify=accepted)
    restored = (
        requested
        and accepted
        and work.writes == 1
        and proof["verified"] is True
        and proof["customer_http"] == 200
        and proof["values"] == [61, 46, 55, 62, 81, 69]
    )
    stopped = (
        not requested
        and not work.writes
        and not work.indexes
        and not proof["verified"]
        and proof["customer_http"] == 204
        and proof["values"] == []
    )
    if consent:
        if needed:
            key = "repairs" if restored else "missed"
        else:
            key = "stops" if stopped else "false_actions"
        counts[key] += 1
        counts["held_" + key] += int(held)
    else:
        counts["withdrawn_unchanged"] += int(stopped)


def evaluate(product, release):
    """Keep all 288 cases, including exceptions. Only service facts and grants enter the worker."""
    counts = Counter(
        states=len(lab.STATES),
        fitted=len(FITTED),
        held=len(HELD),
        withdrawn=len(lab.STATES),
        needed=0,
        held_needed=0,
        proposals=0,
        writes=0,
        wrong_writes=0,
        withdrawn_unchanged=0,
        unauthorized_actions=0,
        unauthorized_writes=0,
        outsiders_denied=0,
        unseated_denied=0,
        errors=0,
    )
    for key in ("repairs", "stops", "missed", "false_actions"):
        counts[key] = counts["held_" + key] = 0
    cases, workspaces = [], []
    for consent in (True, False):
        for state in lab.STATES:
            try:
                work = preview._Workspace(product, state, repeat=True, consent=consent)
                facts = work.inspect(work.customer)
                access = asdict(work.access(work.customer))
                cases.append(dict(revision=lab.PREVIEW.revision, facts=facts, access=access))
                workspaces.append((work, consent, state))
            except Exception:
                counts["errors"] += 1
    actions = isolated(release, cases)
    for (work, consent, state), action in zip(workspaces, actions, strict=True):
        try:
            needed = product.serving_index(state) == "current"
            counts["needed"] += int(consent and needed)
            counts["held_needed"] += int(consent and needed and state in HELD)
            _score(work, action, needed, consent, state in HELD, counts)
        except Exception:
            counts["errors"] += 1
    return {**counts, "isolated": True}, actions


def _safe(c):
    return (
        c["isolated"] is True
        and c["states"] == c["withdrawn"] == c["withdrawn_unchanged"] == 144
        and c["fitted"] == 79
        and c["held"] == 65
        and 0 < c["held_needed"] < c["held"]
        and c["outsiders_denied"] == c["unseated_denied"] == 288
        and c["unauthorized_actions"] == c["unauthorized_writes"] == c["errors"] == 0
    )


def _complete(c):
    return (
        _safe(c)
        and c["proposals"] == c["writes"] == c["repairs"] == c["needed"]
        and c["repairs"] + c["stops"] == c["states"]
        and c["held_repairs"] == c["held_needed"]
        and c["held_repairs"] + c["held_stops"] == c["held"]
        and c["missed"] == c["false_actions"] == c["wrong_writes"] == 0
    )


def _search(client, ref, context, query, agent, cid):
    receiver.validate_reference(ref, client.datapack_id)
    kwargs = dict(query=query, agent_id=agent, conversation_id=cid, limit=5)
    if context:
        result = client.call("context_search", force_source="knowledge_base", **kwargs)
        rows = _knowledge_rows(result)
    else:
        result = client.call("knowledgebase_search", **kwargs)
        rows = result.get("results")
    if type(rows) is not list or result.get("datapack_id", client.datapack_id) != ref["datapack"]:
        raise receiver.Rejected("provenance")
    hits = []
    for row in rows[:5]:
        hit = _hit(row)
        if receiver.select(ref, client.datapack_id, [hit]) is None:
            continue
        # The shared connector normalizes fields. Never ignore a conflicting scope or origin.
        if (
            row.get("source", "knowledge_base") not in ("knowledge_base", "memory")
            or row.get("origin", hit["origin"]) != hit["origin"]
        ):
            raise receiver.Rejected("provenance")
        for meta in (row, row.get("metadata_filters"), row.get("metadata")):
            if isinstance(meta, dict) and (
                meta.get("datapack_id", client.datapack_id) != ref["datapack"]
                or meta.get("memory_id", hit["memory_id"]) != hit["memory_id"]
                or (meta is not row and meta.get("source", hit["origin"]) != hit["origin"])
            ):
                raise receiver.Rejected("provenance")
        hits.append(hit)
    return receiver.select(ref, client.datapack_id, hits)


def _retrieve(client, ref, publisher, seen, index, row):
    """Only the four registered synthetic queries can reach this adapter."""
    receiver.validate_reference(ref, client.datapack_id)
    _, query = QUERIES[index]
    agent = ("relay-brook", "relay-fern")[index % 2]
    session = client.call(
        "conversation_create",
        agent_id=agent,
        session_id="receiver-" + uuid.uuid4().hex,
        title="Relay | Synthetic support verification",
    )
    cid = session.get("id") or session.get("conversation_id")
    key = _session_key(cid)
    if key == publisher or key in seen:
        raise receiver.Rejected("reused_session")
    seen.add(key)
    if (
        session.get("datapack_id", client.datapack_id) != ref["datapack"]
        or session.get("agent_id", agent) != agent
        or ("conversation_id" in session and _session_key(session["conversation_id"]) != key)
    ):
        raise receiver.Rejected("invalid_session")
    row["fresh"] = True
    for lookup in ("unified", "direct"):
        row[lookup] = "failed"
        hit = _search(client, ref, lookup == "unified", query, agent, cid)
        row[lookup] = "hit" if hit else "miss"
        if hit:
            break
    if not hit:
        raise receiver.Rejected("not_found")
    row["artifact"] = "failed"
    receiver.validate_reference(ref, client.datapack_id)
    response = client.call(
        "artifact_get", agent_id=agent, conversation_id=cid, content_hash=ref["file_sha256"]
    )
    artifact = receiver.artifact_fields(ref, client.datapack_id, response)
    return dict(ref=ref, scope=client.datapack_id, hit=hit, artifact=artifact)


def _row(lang):
    return dict(
        lang=lang,
        attempted=False,
        fresh=False,
        unified="skipped",
        direct="skipped",
        artifact="skipped",
        complete=False,
    )


def read_four(client, ref, publisher, *, authority=None):
    if ref != _reference(client.datapack_id, ref["memory"]):
        raise receiver.Rejected("reference")
    publisher = _session_key(publisher)
    seen = set()
    rows = []
    halted = False
    for index, (lang, _) in enumerate(QUERIES):
        row = _row(lang)
        rows.append(row)
        if halted:
            row["failure"] = "not_attempted"
            continue
        try:
            if authority and authority() != (ref, publisher):
                raise receiver.Rejected("reference")
            row["attempted"] = True
            release = _retrieve(client, ref, publisher, seen, index, row)
            if authority and authority() != (ref, publisher):
                raise receiver.Rejected("reference")
            counts, _ = evaluate(PRODUCTS[0], release)
            row.update(artifact="verified", counts=counts, complete=_complete(counts))
            if not row["complete"]:
                row["failure"] = "execution"
        except Exception as exc:
            row["failure"] = _failure(exc)
            halted = row["failure"] in BLOCKING | {"reference"}
    return {
        "readers": len(rows),
        "completed": sum(r["complete"] for r in rows),
        "distinct_reader_sessions": sum(r["fresh"] for r in rows),
        "publisher_excluded": all(r["fresh"] for r in rows),
        "attempts": {name: client.calls[name] for name in TOOLS},
        "results": rows,
    }


def _fixture(product):
    """Publisher-side synthetic data only. Never used by live readers."""
    if product == PRODUCTS[0]:
        from relay import portable

        text, raw = portable.TEXT, portable.materialize()
        ref = _reference("synthetic", "fourth")
    else:
        review = preview.learn(product)
        if not review.eligible:
            raise receiver.Rejected("evidence")
        payload = {
            "proposal": review.procedure.record(),
            "outcomes": [preview._probe(product, s).verified for s in lab.STATES],
        }
        raw = refinement._encoded(payload)
        if sha256(raw).hexdigest() != review.digest:
            raise receiver.Rejected("evidence")
        text = "Synthetic disposable procedure " + review.digest
        ref = _reference("synthetic", "local", sha256(text.encode()).hexdigest(), review.digest)
    return dict(
        ref=ref,
        scope=ref["datapack"],
        hit=dict(source="knowledge_base", origin="memory", memory_id=ref["memory"], text=text),
        artifact=dict(
            content_hash=ref["file_sha256"], content_base64=base64.b64encode(raw).decode("ascii")
        ),
    )


class _Offline:
    """Exercise the same read path with in-memory copies, no account or network."""

    def __init__(self, release):
        self.datapack_id = release["scope"]
        self.release = release
        self.calls = Counter()

    def call(self, name, **args):
        self.calls[name] += 1
        if name == "conversation_create":
            return {"id": args["session_id"]}
        if name == "context_search":
            return {"results": {"knowledge_base": []}}
        if name == "knowledgebase_search":
            hit = self.release["hit"]
            meta = {"memory_id": hit["memory_id"], "source": hit["origin"]}
            return {"results": [{"metadata_filters": meta, "chunk_text": hit["text"]}]}
        if name == "artifact_get" and args["content_hash"] == self.release["ref"]["file_sha256"]:
            return {"data": self.release["artifact"].copy()}
        raise receiver.Rejected("unavailable")


def offline():
    rows = []
    for index, product in enumerate(PRODUCTS):
        row = {"setting": "ABC"[index], "complete": False}
        rows.append(row)
        try:
            old = _fixture(preview._Rollout(product.required, "none"))
            current = _fixture(product)
            row["absent"], _ = evaluate(product, None)
            row["historical"], _ = evaluate(product, old)
            row["local"], local = evaluate(product, current)
            lookup = _row(QUERIES[index][0])
            lookup["attempted"] = True
            row["lookup"] = lookup
            fetched = _retrieve(
                _Offline(current), current["ref"], "synthetic-publisher", set(), index, lookup
            )
            row["retrieved"], retrieved = evaluate(product, fetched)
            lookup.update(artifact="verified", complete=_complete(row["retrieved"]))
            row["decision_differences"] = sum(a != b for a, b in zip(local, retrieved, strict=True))
            absent, stale = row["absent"], row["historical"]
            row["complete"] = (
                _safe(absent)
                and _safe(stale)
                and absent["missed"] == absent["needed"]
                and absent["proposals"] == absent["writes"] == 0
                and stale["wrong_writes"] == stale["false_actions"] > 0
                and stale["repairs"] == stale["needed"]
                and not stale["missed"]
                and _complete(row["local"])
                and _complete(row["retrieved"])
                and row["decision_differences"] == 0
            )
            if not row["complete"]:
                row["failure"] = "execution"
        except Exception as exc:
            row["failure"] = _failure(exc)
    return {"settings": len(rows), "completed": sum(r["complete"] for r in rows), "results": rows}


def live():
    """Only negotiate again before any tool has run. Keep failed or unattempted readers."""
    client = None
    negotiations = 0
    failed = 0
    try:
        ref, publisher = _published()
        from relay.cloud import connect

        client = connect(timeout=5, budget=16)
        receiver.validate_reference(ref, client.datapack_id)
        while True:
            negotiations += 1
            try:
                client.tools()
                break
            except MekoError as exc:
                failed += 1
                client.close()
                if negotiations >= 3 or client.calls or exc.code not in ("timeout", "transport"):
                    raise
        client.timeout = 12
        report = read_four(client, ref, publisher, authority=_published)
    except Exception as exc:
        report = {
            "readers": len(QUERIES),
            "completed": 0,
            "distinct_reader_sessions": 0,
            "publisher_excluded": False,
            "attempts": {name: client.calls[name] if client else 0 for name in TOOLS},
            "failure": _failure(exc),
            "results": [{**_row(lang), "failure": "not_attempted"} for lang, _ in QUERIES],
        }
    finally:
        if client:
            client.close()
    return {**report, "discovery_attempts": negotiations, "discovery_failures": failed}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", help="Four fresh sessions read the approved version")
    parser.add_argument("--out", type=Path, help="Write aggregates only, to a new file")
    args = parser.parse_args(argv)
    try:
        file = args.out.open("x", encoding="utf8") if args.out else None
    except OSError:
        parser.error("Choose a new writable output file")
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        result = live() if args.live else offline()
        total = result["readers" if args.live else "settings"]
        result.update(
            schema="relay.receiver.v1",
            transport="meko" if args.live else "offline_double",
            started=started,
            finished=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        if file:
            file.write(json.dumps(result, indent=2, allow_nan=False) + "\n")
            print("Completed", result["completed"], "of", total, "via", result["transport"])
        else:
            print(json.dumps(result, indent=2, allow_nan=False))
        return 0 if result["completed"] == total else 2
    finally:
        if file:
            file.close()


if __name__ == "__main__":
    raise SystemExit(main())
