"""Interpret one approved finite procedure using only the Python standard library.

The trusted adapter supplies the independent pins, vocabulary, scoped search
result and current access checks. No file access, learning or operation dispatch.
The executable entry point reads one batch from stdin and emits decisions only.
"""

from __future__ import annotations

import base64
import json
import sys
from dataclasses import dataclass
from hashlib import sha256
from importlib.util import find_spec
from itertools import product
from math import prod

ACCESS = frozenset(("consent", "same_workspace", "paid", "seat", "report_access"))
FORMAT = "relay.exceptions.v1"


class Rejected(ValueError):
    """Only fixed local reason codes may cross the process boundary."""


def _exact(obj, keys):
    return type(obj) is dict and obj.keys() == set(keys)


def _identifier(value):
    return type(value) is str and 0 < len(value) <= 256 and value.isprintable() and value.strip() == value


def _digest(value):
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def validate_reference(ref, scope):
    """Field order defines the evidence table order. Nothing here comes from search."""
    identifiers = ("datapack", "memory", "action", "revision")
    if (
        not _exact(ref, (*identifiers, "file_sha256", "text_sha256", "columns"))
        or not all(_identifier(ref[k]) for k in identifiers)
        or ref["datapack"] != scope
        or not _digest(ref["file_sha256"])
        or not _digest(ref["text_sha256"])
        or type(ref["columns"]) is not list
        or not 1 <= len(ref["columns"]) <= 12
    ):
        raise Rejected("reference")
    domains = {}
    for pair in ref["columns"]:
        if type(pair) is not list or len(pair) != 2:
            raise Rejected("reference")
        name, values = pair
        if (
            not _identifier(name)
            or name in ACCESS
            or name in domains
            or type(values) is not list
            or not 2 <= len(values) <= 16
            or not all(type(v) is bool or _identifier(v) for v in values)
            or len(set(values)) != len(values)
        ):
            raise Rejected("reference")
        domains[name] = values
    if prod(map(len, domains.values())) > 1024:
        raise Rejected("reference")
    return domains


def select(ref, scope, hits):
    """A clean miss permits a second lookup. A conflicting candidate does not."""
    validate_reference(ref, scope)
    if type(hits) is not list or len(hits) > 5:
        raise Rejected("provenance")
    selected = None
    for row in hits:
        if type(row) is not dict or type(row.get("text")) is not str or not row["text"].strip():
            raise Rejected("provenance")
        same_memory = row.get("memory_id") == ref["memory"]
        try:
            same_text = sha256(row["text"].encode("utf8")).hexdigest() == ref["text_sha256"]
        except UnicodeError:
            raise Rejected("provenance") from None
        if not (same_memory or same_text):
            continue
        if not (
            same_memory
            and same_text
            and row.get("source") == "knowledge_base"
            and row.get("origin") == "memory"
            and row.get("datapack_id", scope) == scope
        ):
            raise Rejected("provenance")
        selected = {k: row[k] for k in ("source", "origin", "memory_id", "text")}
    return selected


def artifact_fields(ref, scope, response):
    """Discard envelope fields unrelated to verifying this artifact."""
    if type(response) is not dict:
        raise Rejected("artifact")
    data = response.get("data", response)
    if type(data) is not dict:
        raise Rejected("artifact")
    for item in (response, data):
        if (
            item.get("error")
            or item.get("status") in ("failed", "error")
            or item.get("datapack_id", scope) != scope
            or item.get("content_hash", ref["file_sha256"]) != ref["file_sha256"]
            or item.get("content_base64", data.get("content_base64")) != data.get("content_base64")
        ):
            raise Rejected("artifact")
    encoded = data.get("content_base64")
    if type(encoded) is not str or not 1 <= len(encoded) <= 5464:
        raise Rejected("artifact")
    return {k: data[k] for k in ("content_hash", "content_base64", "datapack_id") if k in data}


def _payload(ref, scope, response):
    encoded = artifact_fields(ref, scope, response)["content_base64"]
    try:
        raw = base64.b64decode(encoded, validate=True)
        if (
            len(raw) > 4096
            or base64.b64encode(raw).decode("ascii") != encoded
            or sha256(raw).hexdigest() != ref["file_sha256"]
        ):
            raise Rejected("artifact")
        obj = json.loads(raw.decode("ascii"))
        if _canonical(obj) != raw:
            raise Rejected("artifact")
        return obj
    except (ValueError, RecursionError):
        raise Rejected("artifact") from None


@dataclass(frozen=True)
class Procedure:
    revision: str
    action: str
    columns: tuple
    required: tuple
    witness: tuple
    exclusions: tuple

    def decide(self, revision, facts, access):
        if (
            revision != self.revision
            or not _exact(access, ACCESS)
            or not all(v is True for v in access.values())
            or not _exact(facts, (k for k, _ in self.columns))
            or any(type(facts[k]) not in (str, bool) or facts[k] not in vals for k, vals in self.columns)
            or any(facts[k] != v for k, v in self.required)
        ):
            return None
        changed = {k for k, v in self.witness if facts[k] != v}
        if any(changed.issuperset(group) for group in self.exclusions):
            return None
        return self.action


def _decode(ref, domains, obj):
    if not _exact(obj, ("proposal", "outcomes")):
        raise Rejected("schema")
    record = obj["proposal"]
    if (
        not _exact(record, ("schema", "rule", "witness", "except_all_changed"))
        or record["schema"] != FORMAT
    ):
        raise Rejected("schema")
    rule = record["rule"]
    witness = record["witness"]
    if (
        not _exact(rule, ("action", "revision", "when", "observed_values"))
        or rule["action"] != ref["action"]
        or rule["revision"] != ref["revision"]
        or _canonical(rule["observed_values"]) != _canonical(domains)
        or not _exact(witness, domains)
        or any(type(witness[k]) not in (str, bool) or witness[k] not in vals for k, vals in domains.items())
        or type(rule["when"]) is not dict
        or not rule["when"]
        or any(type(v) not in (str, bool) or v != witness.get(k) for k, v in rule["when"].items())
    ):
        raise Rejected("schema")
    groups = record["except_all_changed"]
    if type(groups) is not list or len(groups) > 35:
        raise Rejected("schema")
    accepted = []
    for group in groups:
        if (
            type(group) is not list
            or not 2 <= len(group) <= 3
            or group != [k for k in domains if k in group]
            or set(group).intersection(rule["when"])
            or any(set(g) <= set(group) or set(group) <= set(g) for g in accepted)
        ):
            raise Rejected("schema")
        accepted.append(tuple(group))
    if accepted != sorted(accepted, key=lambda g: (len(g), g)):
        raise Rejected("schema")
    procedure = Procedure(
        ref["revision"],
        ref["action"],
        tuple((k, tuple(v)) for k, v in domains.items()),
        tuple(rule["when"].items()),
        tuple(witness.items()),
        tuple(accepted),
    )
    labels = obj["outcomes"]
    if type(labels) is not list or len(labels) != prod(map(len, domains.values())):
        raise Rejected("evidence")
    # Validate the frozen program against every supplied label, then discard the labels.
    for state, label in zip(product(*domains.values()), labels, strict=True):
        decision = procedure.decide(ref["revision"], dict(zip(domains, state)), dict.fromkeys(ACCESS, True))
        if (decision is not None) is not label:
            raise Rejected("evidence")
    return procedure


def receive(ref, scope, hit, artifact):
    """Independently verify both returned objects before exposing any procedure."""
    if select(ref, scope, [hit]) is None:
        raise Rejected("provenance")
    return _decode(ref, validate_reference(ref, scope), _payload(ref, scope, artifact))


def _worker():
    if not (sys.flags.isolated and sys.flags.no_site) or any(find_spec(p) for p in ("relay", "tools")):
        raise Rejected("isolation")
    data = sys.stdin.buffer.read(512 * 1024 + 1)
    if len(data) > 512 * 1024:
        raise Rejected("batch")
    request = json.loads(data)
    if not _exact(request, ("release", "cases")) or type(request["cases"]) is not list:
        raise Rejected("batch")
    cases = request["cases"]
    if len(cases) > 2048 or not all(_exact(c, ("revision", "facts", "access")) for c in cases):
        raise Rejected("batch")
    release = request["release"]
    procedure = receive(**release) if release is not None else None
    decisions = [procedure.decide(**case) if procedure else None for case in cases]
    return {"isolated": True, "decisions": decisions}


if __name__ == "__main__":
    try:
        print(json.dumps(_worker(), allow_nan=False))
    except Rejected as error:
        print(json.dumps({"failure": str(error)}))
        sys.exit(2)
    except (KeyError, TypeError, ValueError, RecursionError, OSError):
        print('{"failure":"batch"}')
        sys.exit(2)
