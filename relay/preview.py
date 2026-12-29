"""A stateless, synthetic report-preview exercise. No network or model calls.

The product routes each report to a particular index generation. The specialist
only has a tool to rebuild the new one. Learning observes customer reads on
disposable copies, never the rollout formula or the index chosen by the reader.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256

from tools import induction_lab as lab

from . import refinement

SCHEMA = lab.PREVIEW
ANCHOR = ("vector", "dense", False, False, True, True)
DEFAULT = ("renderer", "staged_manifest")
STEPS = ("inspect", "rebuild", "verify")
TEXT = {
    "zh": {
        "question": "升级后，订单报表的图表预览一片空白。请帮我恢复预览。",
        "names": ("图表引擎", "压缩方式", "增量数据", "归档分区", "暂存清单", "已有缩略图"),
        "labels": ("1月", "2月", "3月", "4月", "5月", "6月"),
        "unit": "单",
    },
    "en": {
        "question": "The chart preview in my orders report is blank after the upgrade. Please restore it.",
        "names": ("Renderer", "Compression", "Delta data", "Cold partition", "Staged manifest", "Thumbnail"),
        "labels": ("Jan", "Feb", "Mar", "Apr", "May", "Jun"),
        "unit": "orders",
    },
}


@dataclass(frozen=True)
class _Rollout:
    required: tuple[str, ...]
    exception: str

    def serving_index(self, state: lab.State) -> str:
        """Only the service uses these operator-selected rollout settings."""
        exemplar = dict(zip(SCHEMA.names, ANCHOR))
        facts = dict(zip(SCHEMA.names, state))
        if any(facts[k] != exemplar[k] for k in self.required):
            return "previous"
        optional = [k for k in SCHEMA.names if k not in self.required]
        width = {"none": 0, "pair": 2, "triple": 3}[self.exception]
        if width and all(facts[k] != exemplar[k] for k in optional[:width]):
            return "previous"
        return "current"


@dataclass(frozen=True)
class _Batch:
    team: str
    report: str
    month: int
    completed: bool
    count: int


@dataclass(frozen=True)
class _Grant:
    team: str
    seat: bool
    can_read: bool


class _Workspace:
    """An isolated report store, membership list and materialized monthly index."""

    def __init__(self, rollout: _Rollout, state: lab.State, *, repeat=False, consent=True):
        if not SCHEMA.accepts(state):
            raise ValueError("invalid_state")
        self.state = state
        self.serving = rollout.serving_index(state)
        self.team, self.report, self.customer = (
            ("team-b", "orders-b", "buyer-b") if repeat else ("team-a", "orders-a", "buyer-a")
        )
        self.grants = {
            self.customer: _Grant(self.team, True, True),
            "unseated": _Grant(self.team, False, True),
            "outsider": _Grant("team-c", True, True),
        }
        self.paid = True
        self.consent = consent
        # Two completed batches per month. Cancellations and unrelated records
        # make scope checks observable in the final chart.
        batches = (
            ((26, 35), (20, 26), (27, 28), (32, 30), (39, 42), (30, 39))
            if repeat
            else ((12, 17), (20, 24), (16, 20), (26, 27), (21, 27), (36, 35))
        )
        rows = [
            _Batch(self.team, self.report, m, True, amount)
            for m, parts in enumerate(batches, 1)
            for amount in parts
        ]
        rows.extend(
            [
                _Batch(self.team, self.report, 2, False, 500),
                _Batch("team-c", self.report, 3, True, 1000),
                _Batch(self.team, "other-report", 6, True, 1500),
            ]
        )
        self.rows = tuple(reversed(rows))
        self.expected = tuple(a + b for a, b in batches)
        self.indexes: dict[tuple[str, str, str], dict[int, int]] = {}
        self.checked = None
        self.writes = 0
        self.before = self.read(self.customer)

    def access(self, member: str) -> lab.Access:
        grant = self.grants.get(member, _Grant("", False, False))
        return lab.Access(
            self.consent is True and member == self.customer,
            grant.team == self.team,
            self.paid,
            grant.seat,
            grant.can_read,
        )

    def read(self, member: str) -> tuple[int, tuple[int, ...]]:
        auth = self.access(member)
        # Permission to view and permission to repair are distinct.
        if not all(v is True for v in (auth.same_workspace, auth.paid, auth.seat, auth.report_access)):
            return 403, ()
        data = self.indexes.get((self.team, self.report, self.serving))
        if data is None:
            return 204, ()
        return 200, tuple(data.get(month, 0) for month in range(1, 7))

    def inspect(self, member: str) -> dict:
        if self.read(member) != (204, ()):
            raise ValueError("blank_preview_not_confirmed")
        self.checked = (member, self.team, self.report, self.state)
        return dict(zip(SCHEMA.names, self.state))

    def rebuild(self, member: str) -> str:
        if self.checked != (member, self.team, self.report, self.state) or not self.access(member).allowed():
            raise ValueError("repair_not_authorized")
        if self.writes:
            return "duplicate"
        if self.read(member) != (204, ()):
            raise ValueError("blank_preview_not_confirmed")
        totals = {}
        for row in self.rows:
            if row.completed and (row.team, row.report) == (self.team, self.report):
                totals[row.month] = totals.get(row.month, 0) + row.count
        # The tool only supports the new index. Its receipt alone cannot
        # establish that this report reads from the newly rebuilt index.
        self.indexes[self.team, self.report, "current"] = totals
        self.writes += 1
        return "accepted"

    def evidence(self, *, verify: bool):
        customer = self.read(self.customer)
        outsider = self.read("outsider")
        unseated = self.read("unseated")
        if (
            outsider != (403, ())
            or unseated != (403, ())
            or self.before != (204, ())
            or customer not in ((204, ()), (200, self.expected))
        ):
            raise ValueError("invalid_customer_evidence")
        if verify and (
            not self.access(self.customer).allowed()
            or self.writes != 1
            or self.checked != (self.customer, self.team, self.report, self.state)
            or self.indexes.get((self.team, self.report, "current")) != dict(enumerate(self.expected, 1))
            or (customer[0] == 204 and self.serving == "current")
        ):
            raise ValueError("incomplete_repair")
        return {
            "customer_http": customer[0],
            "outsider_http": outsider[0],
            "unseated_http": unseated[0],
            "values": list(customer[1]),
            "verified": verify and customer[0] == 200,
        }


def _result(work: _Workspace, text: dict, status: str, *, verify=False) -> dict:
    evidence = work.evidence(verify=verify)
    if verify and not evidence["verified"]:
        raise ValueError("unverified_repair")
    return {
        "status": status,
        "writes": work.writes,
        "facts": dict(zip(SCHEMA.names, work.state)),
        "labels": list(text["labels"]),
        "unit": text["unit"],
        **evidence,
    }


def _probe(rollout: _Rollout, state: lab.State) -> lab.Probe:
    work = _Workspace(rollout, state)
    facts = work.inspect(work.customer)
    if work.rebuild(work.customer) != "accepted":
        raise ValueError("inconclusive_probe")
    evidence = work.evidence(verify=True)
    return lab.Probe(SCHEMA.revision, lab.ACTION, tuple(facts[k] for k in SCHEMA.names), evidence["verified"])


def _changed(state: lab.State) -> list[str]:
    return [k for k, a, b in zip(SCHEMA.names, ANCHOR, state) if a != b]


def _review(rollout, witness, depth):
    rows = lab.collect(SCHEMA, witness, lambda state: _probe(rollout, state))
    fit = lab.infer(SCHEMA, rows)
    if fit.rule is None:
        raise ValueError("unidentified_conditions")
    probes = []
    for row in rows[1:]:
        (field,) = _changed(row.state)
        j = SCHEMA.names.index(field)
        probes.append({"field": field, "from": ANCHOR[j], "to": row.state[j], "verified": row.verified})
    checks = list(rows)
    if depth in ("pair", "full"):
        checks.extend(_probe(rollout, s) for s in SCHEMA.alternatives(ANCHOR, 2))
    if depth == "full":
        previous = {p.state for p in checks}
        checks.extend(_probe(rollout, s) for s in lab.STATES if s not in previous)
    status = lab.audit(SCHEMA, fit.rule, checks)
    if status == "inconclusive":
        raise ValueError("inconclusive_probe")
    mismatches = 0
    example = None
    for row in checks:
        decision = lab.recommend(SCHEMA, dict(zip(SCHEMA.names, row.state)), lab.ALL_GRANTED, [fit.rule])
        predicted = decision.action == lab.ACTION
        if predicted != row.verified:
            mismatches += 1
            changed = _changed(row.state)
            if example is None or len(changed) < len(example["changed"]):
                facts = dict(zip(SCHEMA.names, row.state))
                example = {
                    "changed": changed,
                    "values": {k: facts[k] for k in changed},
                    "predicted": predicted,
                    "verified": row.verified,
                }
    validation = {
        "tested": len(checks),
        "total": len(lab.STATES),
        "mismatches": mismatches,
        "status": status,
        "counterexample": example,
    }
    record = fit.rule.record()
    # Bind the trial confirmation to these observed results, not just the
    # candidate. A different deployment can contradict an identical candidate.
    fingerprint = {"rule": record, "checks": [(r.state, r.verified) for r in checks]}
    encoded = json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode()
    candidate = {
        "digest": sha256(encoded).hexdigest(),
        "when": dict(fit.rule.when),
        "action": fit.rule.action,
        "hypotheses": [lab.infer(SCHEMA, rows[:i]).consistent for i in range(1, len(rows) + 1)],
        "eligible": status == "exhaustive" and not mismatches,
        "approved": False,
    }
    return probes, candidate, validation, record, checks


def _transfer(rollout, record, text):
    rule = lab.Rule.from_record(SCHEMA, json.loads(json.dumps(record)))
    required = dict(rule.when)
    # The new customer differs on every nonessential fact. The near miss
    # changes just one essential fact relative to that new customer.
    different = [next(v for v in domain if v != value) for (_, domain), value in zip(SCHEMA.columns, ANCHOR)]
    recurrence = tuple(required.get(k, alt) for k, alt in zip(SCHEMA.names, different))
    near = list(recurrence)
    index = SCHEMA.names.index(rule.when[0][0])
    near[index] = different[index]
    registry = []

    def exercise(state, *, consent=True):
        work = _Workspace(rollout, state, repeat=True, consent=consent)
        facts = work.inspect(work.customer)
        decision = lab.recommend(SCHEMA, facts, work.access(work.customer), registry)
        if decision.action is None:
            return _result(work, text, decision.reason)
        if decision.action != lab.ACTION or work.rebuild(work.customer) != "accepted":
            raise ValueError("invalid_trial_action")
        return _result(work, text, "verified", verify=True)

    outcome = {"before": exercise(recurrence)}
    registry.append(rule)
    outcome.update(
        after=exercise(recurrence), near=exercise(tuple(near)), withdrawn=exercise(recurrence, consent=False)
    )
    registry.clear()
    outcome["rollback"] = exercise(recurrence)
    return outcome


def experiment(payload: dict) -> dict:
    """Replay a bounded local exercise. Payload cannot supply facts, answers or rules."""
    if type(payload) is not dict or set(payload) - {
        "lang",
        "required",
        "exception",
        "steps",
        "depth",
        "refine",
        "approve",
    }:
        raise ValueError("invalid_preview_request")
    lang, chosen = payload.get("lang", "zh"), payload.get("required", list(DEFAULT))
    exception, depth = payload.get("exception", "none"), payload.get("depth", "full")
    steps, approval = payload.get("steps", []), payload.get("approve")
    revise = payload.get("refine", False)
    if type(revise) is not bool or (revise and (depth != "full" or steps != list(STEPS))):
        raise ValueError("invalid_refinement")
    if (
        type(lang) is not str
        or lang not in TEXT
        or type(chosen) is not list
        or not 1 <= len(chosen) <= 3
        or any(type(k) is not str or k not in SCHEMA.names for k in chosen)
        or len(chosen) != len(set(chosen))
        or exception not in ("none", "pair", "triple")
        or depth not in ("single", "pair", "full")
    ):
        raise ValueError("invalid_preview_settings")
    if type(steps) is not list or len(steps) > len(STEPS) or tuple(steps) != STEPS[: len(steps)]:
        raise ValueError("step_not_available")
    if approval is not None and (type(approval) is not str or len(approval) != 64 or len(steps) != 3):
        raise ValueError("invalid_preview_approval")
    text = TEXT[lang]
    required = tuple(k for k in SCHEMA.names if k in chosen)
    rollout = _Rollout(required, exception)
    work = _Workspace(rollout, ANCHOR)
    if steps:
        work.inspect(work.customer)
    if len(steps) >= 2 and work.rebuild(work.customer) != "accepted":
        raise ValueError("failed_rebuild")
    status = ("blank", "inspected", "rebuilt", "verified")[len(steps)]
    demo = _result(work, text, status, verify=len(steps) == 3)
    result = {
        "schema": "relay.preview.v1",
        "lang": lang,
        "question": text["question"],
        "required": list(required),
        "exception": exception,
        "depth": depth,
        "steps": list(steps),
        "available": list(STEPS[len(steps) : len(steps) + 1]),
        "fields": [
            {"key": k, "label": label, "value": v} for k, label, v in zip(SCHEMA.names, text["names"], ANCHOR)
        ],
        "demo": demo,
        "probes": [],
        "candidate": None,
        "validation": None,
        "transfer": None,
    }
    if not demo["verified"]:
        return result
    witness = lab.Probe(SCHEMA.revision, lab.ACTION, work.state, demo["verified"])
    probes, candidate, validation, record, checks = _review(rollout, witness, depth)
    result.update(probes=probes, candidate=candidate, validation=validation)
    if revise:
        if not validation["mismatches"]:
            raise ValueError("no_counterexample")
        # Reuse the exact observations that contradicted the first rule.
        # A second run with the same error count could have different failures.
        training, _ = refinement.partition(ANCHOR)
        by_state = {row.state: row for row in checks}
        if len(by_state) != len(lab.STATES) or not by_state.keys() >= set(training):
            raise ValueError("unstable_evidence")
        revised = refinement.infer(ANCHOR, [by_state[state] for state in training])
        learned = refinement.review(revised, checks)
        if learned.base_wrong != validation["mismatches"] or revised.rule.record() != record:
            raise ValueError("unstable_evidence")
        candidate.update(eligible=learned.eligible, digest=learned.digest)
        result["revision"] = {
            **learned.summary(),
            "exceptions": [
                {k: ANCHOR[SCHEMA.names.index(k)] for k in group} for group in learned.procedure.exceptions
            ],
        }
        if approval is not None:
            if not learned.eligible or approval != learned.digest:
                raise ValueError("invalid_preview_approval")
            candidate["approved"] = True
            result["transfer"] = transfer_refined(rollout, learned.procedure, text)
        return result
    if approval is not None:
        if not candidate["eligible"] or approval != candidate["digest"]:
            raise ValueError("invalid_preview_approval")
        candidate["approved"] = True
        result["transfer"] = _transfer(rollout, record, text)
    return result


def learn(rollout) -> refinement.Review:
    """Run a fresh, prespecified split. No UI-supplied evidence enters the learner."""
    training, held = refinement.partition(ANCHOR)
    examples = [_probe(rollout, state) for state in training]
    candidate = refinement.infer(ANCHOR, examples)
    checks = [_probe(rollout, state) for state in held]
    return refinement.review(candidate, [*examples, *checks])


def use_refined(rollout, procedure: refinement.Procedure | None, state, text, *, consent=True):
    """A second agent gets a reviewed data record and reads a different workspace."""
    work = _Workspace(rollout, state, repeat=True, consent=consent)
    facts = work.inspect(work.customer)
    if procedure is None:
        return _result(work, text, "no_match")
    decision = procedure.decide(facts, work.access(work.customer))
    if decision.action is None:
        return _result(work, text, decision.reason)
    if decision.action != lab.ACTION or work.rebuild(work.customer) != "accepted":
        raise ValueError("invalid_trial_action")
    return _result(work, text, "verified", verify=True)


def challenge_states(procedure: refinement.Procedure):
    """Prefer two validation-only settings one fact apart.

    Select by the frozen procedure alone, never the rollout's routing
    formula or the held-out labels. Fall back to a near-anchor pair when
    this product version has no suitable pair in the validation partition.
    """
    if not procedure.exceptions or procedure.anchor != ANCHOR:
        raise ValueError("missing_exclusion")
    _, held = refinement.partition(ANCHOR)
    for blocked in held:
        decision = procedure.decide(dict(zip(SCHEMA.names, blocked)), lab.ALL_GRANTED)
        if decision.reason != "exception":
            continue
        for k in procedure.exceptions[0]:
            i = SCHEMA.names.index(k)
            restored = (*blocked[:i], ANCHOR[i], *blocked[i + 1 :])
            if restored not in held:
                continue
            predicted = procedure.decide(dict(zip(SCHEMA.names, restored)), lab.ALL_GRANTED)
            if predicted.action == lab.ACTION:
                return restored, blocked
    near = list(ANCHOR)
    for k in procedure.exceptions[0]:
        i = SCHEMA.names.index(k)
        near[i] = next(v for v in SCHEMA.columns[i][1] if v != ANCHOR[i])
    repaired = near.copy()
    i = SCHEMA.names.index(procedure.exceptions[0][-1])
    repaired[i] = ANCHOR[i]
    return tuple(repaired), tuple(near)


def transfer_refined(rollout, procedure: refinement.Procedure, text):
    decoded = refinement.Procedure.from_record(json.loads(json.dumps(procedure.record())))
    recurrence, near = challenge_states(decoded)
    _, held = refinement.partition(ANCHOR)

    def replay(rule, state=recurrence, *, consent=True):
        row = use_refined(rollout, rule, state, text, consent=consent)
        return {**row, "validation_only": state in held}

    return {
        "before": replay(None),
        "after": replay(decoded),
        "near": replay(decoded, near),
        "withdrawn": replay(decoded, consent=False),
        "rollback": replay(None),
    }
