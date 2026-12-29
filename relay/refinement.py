"""Infer small exceptions to a witnessed preview repair.

No product, customer, authorization or rollout code is imported. Inference gets
79 labels from disposable workspaces. The 65 remaining states are only used
by review(), after the proposal is frozen. No interpreter or SQL is accepted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from itertools import chain
from typing import Iterable

from tools import induction_lab as lab

SCHEMA = lab.PREVIEW
FORMAT = "relay.exceptions.v1"


def _encoded(value: dict) -> bytes:
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode("ascii")


def _changes(state, anchor) -> tuple[str, ...]:
    return tuple(name for name, v, other in zip(SCHEMA.names, state, anchor, strict=True) if v != other)


def partition(anchor: lab.State) -> tuple[tuple, tuple]:
    if not SCHEMA.accepts(anchor):
        raise ValueError("invalid_witness")
    learning = (anchor, *chain.from_iterable(SCHEMA.alternatives(anchor, d) for d in (1, 2, 3)))
    seen = set(learning)
    checking = tuple(s for s in lab.STATES if s not in seen)
    return learning, checking


def _labels(rows, required):
    seen = {}
    for row in rows:
        if (
            not isinstance(row, lab.Probe)
            or not SCHEMA.accepts(row.state)
            or row.revision != SCHEMA.revision
            or row.action != lab.ACTION
            or type(row.verified) is not bool
            or row.state in seen
        ):
            raise ValueError("invalid_probe")
        seen[row.state] = row.verified
    if seen.keys() != set(required):
        raise ValueError("incomplete_coverage")
    return seen


@dataclass(frozen=True)
class Procedure:
    rule: lab.Rule
    anchor: lab.State
    exceptions: tuple[tuple[str, ...], ...]

    def __post_init__(self):
        if (
            self.rule.schema != SCHEMA
            or self.rule.action != lab.ACTION
            or not SCHEMA.accepts(self.anchor)
            or any(
                not set(seen) == set(values)
                for seen, (_, values) in zip(self.rule.support, SCHEMA.columns, strict=True)
            )
            or any(self.anchor[SCHEMA.names.index(k)] != v for k, v in self.rule.when)
            or type(self.exceptions) is not tuple
        ):
            raise ValueError("invalid_procedure")
        required = set(dict(self.rule.when))
        unique = []
        for item in self.exceptions:
            if (
                type(item) is not tuple
                or not 2 <= len(item) <= 3
                or tuple(k for k in SCHEMA.names if k in item) != item
                or required.intersection(item)
                or any(set(other) <= set(item) or set(item) <= set(other) for other in unique)
            ):
                raise ValueError("invalid_exclusion")
            unique.append(item)
        if tuple(sorted(unique, key=lambda v: (len(v), v))) != self.exceptions:
            raise ValueError("noncanonical_exclusions")

    def record(self) -> dict:
        return {
            "schema": FORMAT,
            "rule": self.rule.record(),
            "witness": dict(zip(SCHEMA.names, self.anchor)),
            "except_all_changed": [list(v) for v in self.exceptions],
        }

    @classmethod
    def from_record(cls, record: dict) -> Procedure:
        if (
            type(record) is not dict
            or set(record) != {"schema", "rule", "witness", "except_all_changed"}
            or record["schema"] != FORMAT
            or type(record["witness"]) is not dict
            or set(record["witness"]) != set(SCHEMA.names)
            or type(record["except_all_changed"]) is not list
            or len(record["except_all_changed"]) > 35
            or any(
                type(x) is not list or any(type(k) is not str for k in x)
                for x in record["except_all_changed"]
            )
        ):
            raise ValueError("invalid_record")
        try:
            rule = lab.Rule.from_record(SCHEMA, record["rule"])
            # JSON object order has no meaning. Retain the schema's order.
            when = tuple((key, dict(rule.when)[key]) for key in SCHEMA.names if key in dict(rule.when))
            value = cls(
                lab.Rule(SCHEMA, rule.action, when, rule.support),
                tuple(record["witness"][k] for k in SCHEMA.names),
                tuple(tuple(x) for x in record["except_all_changed"]),
            )
            if _encoded(value.record()) != _encoded(record):
                raise ValueError("noncanonical")
            return value
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ValueError("invalid_record") from exc

    def decide(self, facts: dict, access: lab.Access) -> lab.Decision:
        base = lab.recommend(SCHEMA, facts, access, [self.rule])
        if base.action is None:
            return base
        changed = set(_changes(tuple(facts[k] for k in SCHEMA.names), self.anchor))
        if any(changed.issuperset(exc) for exc in self.exceptions):
            return lab.Decision("exception")
        return base


def infer(anchor: lab.State, rows: Iterable[lab.Probe]) -> Procedure:
    training, _ = partition(anchor)
    observed = _labels(rows, training)
    if observed[anchor] is not True:
        raise ValueError("invalid_witness")
    initial = [
        lab.Probe(SCHEMA.revision, lab.ACTION, s, observed[s])
        for s in training
        if len(_changes(s, anchor)) <= 1
    ]
    basic = lab.infer(SCHEMA, initial)
    if basic.rule is None:
        raise ValueError("ambiguous_base")
    required = set(dict(basic.rule.when))
    failed = set()
    for state, worked in observed.items():
        delta = _changes(state, anchor)
        if not worked and required.isdisjoint(delta):
            failed.add(delta)
    # Smaller counterexamples cover every strict superset. Reject any
    # generalization inconsistent with even one of the training observations.
    minimal = [item for item in failed if not any(set(v) < set(item) for v in failed)]
    exclusions = tuple(sorted(minimal, key=lambda v: (len(v), v)))
    procedure = Procedure(basic.rule, anchor, exclusions)
    for state, worked in observed.items():
        proposal = procedure.decide(dict(zip(SCHEMA.names, state)), lab.ALL_GRANTED)
        if (proposal.action == lab.ACTION) != worked:
            raise ValueError("outside_class")
    return procedure


@dataclass(frozen=True)
class Review:
    procedure: Procedure
    digest: str
    fitted: int
    checked: int
    base_wrong: int
    false_actions: int
    missed: int
    useful: int
    held_positive: int

    @property
    def eligible(self):
        return self.false_actions == self.missed == 0 and self.fitted + self.checked == len(lab.STATES)

    def summary(self) -> dict:
        return {
            key: getattr(self, key)
            for key in (
                "digest",
                "fitted",
                "checked",
                "base_wrong",
                "false_actions",
                "missed",
                "useful",
                "held_positive",
                "eligible",
            )
        }


def review(procedure: Procedure, rows: Iterable[lab.Probe]) -> Review:
    labels = _labels(rows, lab.STATES)
    training, verification = partition(procedure.anchor)
    false_actions = missed = base_wrong = 0
    for state, worked in labels.items():
        facts = dict(zip(SCHEMA.names, state))
        action = procedure.decide(facts, lab.ALL_GRANTED).action
        proposed = lab.recommend(SCHEMA, facts, lab.ALL_GRANTED, [procedure.rule]).action
        base_wrong += int((proposed == lab.ACTION) != worked)
        false_actions += int(not worked and action is not None)
        missed += int(worked and action != lab.ACTION)
    signed = {"proposal": procedure.record(), "outcomes": [labels[s] for s in lab.STATES]}
    return Review(
        procedure,
        sha256(_encoded(signed)).hexdigest(),
        len(training),
        len(verification),
        base_wrong,
        false_actions,
        missed,
        sum(labels.values()),
        sum(labels[s] for s in verification),
    )
