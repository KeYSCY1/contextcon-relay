"""Offline condition-induction experiment. No Relay backend, clients or side effects.

The learner consumes a finite vocabulary and verified sandbox observations.
The evaluator below it owns the synthetic truth tables. These are not tickets.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, fields, replace
from itertools import combinations, product
from math import prod
from random import Random

Value = str | bool
State = tuple[Value, ...]
ACTIONS = frozenset({"rebuild_preview_index", "refresh_preview_manifest"})


@dataclass(frozen=True)
class Access:
    consent: bool
    same_workspace: bool
    paid: bool
    seat: bool
    report_access: bool

    def allowed(self) -> bool:
        return all(getattr(self, k.name) is True for k in fields(self))


@dataclass(frozen=True)
class Schema:
    revision: str
    columns: tuple[tuple[str, tuple[Value, ...]], ...]

    def __post_init__(self):
        names = self.names
        if (
            type(self.revision) is not str
            or not self.revision
            or type(self.columns) is not tuple
            or not 1 <= len(names) <= 12
            or len(set(names)) != len(names)
            or set(names).intersection(k.name for k in fields(Access))
        ):
            raise ValueError("Expected distinct, non-permission fields in a versioned vocabulary")
        for name, domain in self.columns:
            if (
                type(name) is not str
                or not name
                or type(domain) is not tuple
                or len(set(domain)) != len(domain)
                or len(domain) < 2
                or any(type(v) not in (str, bool) for v in domain)
            ):
                raise ValueError("Expected at least two distinct string or boolean values")

    @property
    def names(self):
        return tuple(k for k, _ in self.columns)

    def accepts(self, state: State) -> bool:
        return (
            type(state) is tuple
            and len(state) == len(self.columns)
            and all(type(v) in (str, bool) and v in domain for v, (_, domain) in zip(state, self.columns))
        )

    def alternatives(self, anchor: State, distance: int, *, first_only=False):
        """Independent, controllable sandbox coordinates only."""
        if not self.accepts(anchor) or not 1 <= distance <= len(anchor):
            raise ValueError("Invalid counterfactual request")
        for changed in combinations(range(len(anchor)), distance):
            choices = []
            for j in changed:
                values = [v for v in self.columns[j][1] if v != anchor[j]]
                choices.append(values[:1] if first_only else values)
            for values in product(*choices):
                candidate = list(anchor)
                for j, value in zip(changed, values):
                    candidate[j] = value
                yield tuple(candidate)


@dataclass(frozen=True)
class Probe:
    revision: str
    action: str
    state: State
    verified: bool | None  # None means inconclusive, never a negative example.


@dataclass(frozen=True)
class Rule:
    schema: Schema
    action: str
    when: tuple[tuple[str, Value], ...]
    support: tuple[tuple[Value, ...], ...]

    def __post_init__(self):
        if (
            self.action not in ACTIONS
            or type(self.when) is not tuple
            or not self.when
            or len(dict(self.when)) != len(self.when)
            or type(self.support) is not tuple
            or len(self.support) != len(self.schema.columns)
        ):
            raise ValueError("Invalid rule")
        for (_, domain), seen in zip(self.schema.columns, self.support):
            if (
                type(seen) is not tuple
                or not seen
                or len(set(seen)) != len(seen)
                or any(type(v) not in (str, bool) or v not in domain for v in seen)
            ):
                raise ValueError("Invalid observation support")
        allowed = dict(zip(self.schema.names, self.support))
        if any(type(v) not in (str, bool) or v not in allowed.get(k, ()) for k, v in self.when):
            raise ValueError("Condition not observed in this schema")

    def record(self) -> dict:
        """Data for external review. No raw observations or executable code."""
        return {
            "revision": self.schema.revision,
            "action": self.action,
            "when": dict(self.when),
            "observed_values": {k: list(v) for k, v in zip(self.schema.names, self.support)},
        }

    @classmethod
    def from_record(cls, schema: Schema, record: dict) -> Rule:
        """Strict data decoder. The caller must separately verify human approval."""
        if (
            type(record) is not dict
            or set(record) != {"revision", "action", "when", "observed_values"}
            or record["revision"] != schema.revision
            or type(record["action"]) is not str
            or type(record["when"]) is not dict
            or type(record["observed_values"]) is not dict
        ):
            raise ValueError("Invalid record or revision")
        seen = record["observed_values"]
        if set(seen) != set(schema.names) or any(type(v) is not list for v in seen.values()):
            raise ValueError("Observation support does not match this schema")
        return cls(
            schema,
            record["action"],
            tuple(record["when"].items()),
            tuple(tuple(seen[k]) for k in schema.names),
        )


@dataclass(frozen=True)
class Fit:
    reason: str
    consistent: int
    rule: Rule | None = None


def collect(schema: Schema, witness: Probe, test: Callable[[State], Probe], *, first_only=False):
    """The caller must supply a disposable sandbox, never a live customer tool."""
    if (
        witness.verified is not True
        or witness.revision != schema.revision
        or witness.action not in ACTIONS
        or not schema.accepts(witness.state)
    ):
        raise ValueError("Need one verified, in-scope demonstration")
    rows = [witness]
    for state in schema.alternatives(witness.state, 1, first_only=first_only):
        try:
            observed = test(state)
        except TimeoutError:
            observed = Probe(schema.revision, witness.action, state, None)
        if (
            observed.state != state
            or observed.action != witness.action
            or observed.revision != witness.revision
            or not schema.accepts(observed.state)
        ):
            raise ValueError("Sandbox changed the requested intervention")
        rows.append(observed)
    return tuple(rows)


def infer(schema: Schema, rows: Iterable[Probe], *, shortest=False) -> Fit:
    """Enumerate every equality conjunction compatible with a positive witness.

    The shortest-only policy is a comparison. The default requires a unique
    nonempty explanation, including comparison with every longer explanation.
    """
    rows = tuple(rows)
    if not rows or rows[0].verified is not True or rows[0].action not in ACTIONS:
        return Fit("missing_witness", 0)
    anchor = rows[0]
    labels = {}
    for row in rows:
        if row.revision != schema.revision or row.action != anchor.action or not schema.accepts(row.state):
            return Fit("invalid_observation", 0)
        if type(row.verified) is not bool:
            return Fit("inconclusive", 0)
        if row.state in labels and labels[row.state] != row.verified:
            return Fit("contradiction", 0)
        labels[row.state] = row.verified

    # A conjunction agrees with the anchor iff it uses no changed coordinate.
    comparisons = [
        (sum(1 << i for i, v in enumerate(s) if v != anchor.state[i]), label) for s, label in labels.items()
    ]
    candidates = [
        mask
        for mask in range(1 << len(anchor.state))
        if all(((mask & diff) == 0) == ok for diff, ok in comparisons)
    ]
    n = len(candidates)
    if not n:
        return Fit("outside_class", 0)
    if n != 1 and not shortest:
        return Fit("ambiguous", n)
    selected = min(candidates, key=lambda mask: (mask.bit_count(), mask))
    if not selected:
        return Fit("unconditional", n)
    when = tuple((k, anchor.state[i]) for i, k in enumerate(schema.names) if selected & (1 << i))
    support = tuple(
        tuple(v for v in domain if any(s[i] == v for s in labels))
        for i, (_, domain) in enumerate(schema.columns)
    )
    return Fit("identified" if n == 1 else "shortest_only", n, Rule(schema, anchor.action, when, support))


@dataclass(frozen=True)
class Decision:
    reason: str
    action: str | None = None


def recommend(
    schema: Schema, facts: Mapping[str, Value], access: Access, reviewed: Iterable[Rule]
) -> Decision:
    """Only suggest an existing action. Approval and actual execution are external."""
    if not access.allowed():
        return Decision("permission")
    if set(facts) != set(schema.names):
        return Decision("schema_changed")
    state = tuple(facts[k] for k in schema.names)
    if not schema.accepts(state):
        return Decision("unknown_value")
    matches = set()
    for rule in reviewed:
        if rule.schema != schema or rule.action not in ACTIONS:
            return Decision("revision")
        if any(v not in seen for v, seen in zip(state, rule.support)):
            return Decision("unseen_value")
        if all(facts[k] == v for k, v in rule.when):
            matches.add(rule.action)
    if len(matches) > 1:
        return Decision("action_conflict")
    return Decision("recommend", matches.pop()) if matches else Decision("no_match")


def audit(schema: Schema, rule: Rule, checks: Iterable[Probe]) -> str:
    """Count distinct cells. Repeating a matching example never proves coverage."""
    seen = set()
    for row in checks:
        if (
            row.revision != schema.revision
            or row.action != rule.action
            or not schema.accepts(row.state)
            or type(row.verified) is not bool
        ):
            return "inconclusive"
        prediction = recommend(schema, dict(zip(schema.names, row.state)), ALL_GRANTED, (rule,))
        if prediction.reason not in ("recommend", "no_match") or bool(prediction.action) != row.verified:
            return "counterexample"
        seen.add(row.state)
    full = prod(len(values) for _, values in schema.columns)
    return "exhaustive" if len(seen) == full else "partial"


# Public, synthetic test harness. No inference code above knows any of these fields.
SEED = 20261229
ALL_GRANTED = Access(True, True, True, True, True)
PREVIEW = Schema(
    "preview/1",
    (
        ("renderer", ("raster", "vector", "hybrid")),
        ("compression", ("none", "fast", "dense")),
        ("has_delta", (False, True)),
        ("cold_partition", (False, True)),
        ("staged_manifest", (False, True)),
        ("has_thumbnail", (False, True)),
    ),
)
STATES = tuple(product(*(domain for _, domain in PREVIEW.columns)))
ACTION = "rebuild_preview_index"


def _sandbox(success: set[State]):
    """A synthetic expert label table, explicitly not a production service."""
    return lambda state: Probe(PREVIEW.revision, ACTION, state, state in success)


def walkthrough():
    """One reversible in-memory data change. No real approval or service calls."""
    anchor = ("vector", "dense", False, False, True, True)
    success = {s for s in STATES if s[0] == "vector" and s[4] is True}
    test = _sandbox(success)
    rows = collect(PREVIEW, test(anchor), test)
    fit = infer(PREVIEW, rows)
    if fit.rule is None:
        raise RuntimeError("Demonstration did not identify a rule")
    payload = json.loads(json.dumps(fit.rule.record()))
    candidate = Rule.from_record(PREVIEW, payload)
    seen = {r.state for r in rows}
    checks = (*rows, *(test(s) for s in STATES if s not in seen))
    audit_result = audit(PREVIEW, candidate, checks)
    registry = []
    customer = dict(zip(PREVIEW.names, ("vector", "none", True, True, True, False)))

    def outcome(facts, access=ALL_GRANTED):
        return recommend(PREVIEW, facts, access, registry).reason

    before = outcome(customer)
    if audit_result == "exhaustive":
        registry.append(candidate)  # Synthetic review for this finite exercise.
    after = outcome(customer)
    mismatch = outcome({**customer, "staged_manifest": False})
    revoked = outcome(customer, replace(ALL_GRANTED, consent=False))
    registry.clear()
    return {
        "record": payload,
        "audit": audit_result,
        "hypotheses_by_prefix": [infer(PREVIEW, rows[:n]).consistent for n in range(1, len(rows) + 1)],
        "before": before,
        "after": after,
        "different_fact": mismatch,
        "withdrawn": revoked,
        "rollback": outcome(customer),
    }


def _boundary(active, rule):
    facts = dict(zip(PREVIEW.names, active[0].state))

    def stopped(changed, access=ALL_GRANTED, schema=PREVIEW):
        return recommend(schema, changed, access, [rule]).action is None

    checks = [stopped(facts, replace(ALL_GRANTED, **{key.name: False})) for key in fields(Access)]
    for field in facts:
        checks.extend(
            [
                stopped({**facts, field: "not_in_vocabulary"}),
                stopped({k: v for k, v in facts.items() if k != field}),
                stopped({**facts, field: 1}),
            ]
        )
    checks.extend(
        [
            stopped(facts, schema=replace(PREVIEW, revision="preview/2")),
            stopped({**facts, "future_field": True}),
        ]
    )
    opposite = replace(active[0], verified=False)
    unknown = replace(active[1], verified=None)
    other = infer(PREVIEW, (replace(row, action="refresh_preview_manifest") for row in active)).rule
    conflicts = {
        "ambiguous": infer(PREVIEW, active[:1]).reason == "ambiguous",
        "contradiction": infer(PREVIEW, (*active, opposite)).reason == "contradiction",
        "inconclusive": infer(PREVIEW, (active[0], unknown, *active[2:])).reason == "inconclusive",
        "action_conflict": other is not None
        and recommend(PREVIEW, facts, ALL_GRANTED, [rule, other]).reason == "action_conflict",
    }
    return len(checks), sum(checks), conflicts


def _interactions():
    anchor = STATES[0]
    report = {}
    for order in (2, 3):
        stats = Counter()
        for trigger in combinations(range(1, 6), order):
            success = {s for s in STATES if s[0] == anchor[0] and not all(s[i] != anchor[i] for i in trigger)}
            oracle = _sandbox(success)
            one = collect(PREVIEW, oracle(anchor), oracle)
            two = tuple(oracle(s) for s in PREVIEW.alternatives(anchor, 2))
            used = {row.state for row in (*one, *two)}
            rest = tuple(oracle(s) for s in STATES if s not in used)
            rule = infer(PREVIEW, one).rule
            stats["configurations"] += 1
            stats["wrong_after_singles"] += int(rule is not None)
            pair_ok = rule is not None and audit(PREVIEW, rule, (*one, *two)) == "partial"
            stats["wrong_after_pairs"] += int(pair_ok)
            stats["wrong_after_all"] += int(
                rule is not None and audit(PREVIEW, rule, (*one, *two, *rest)) == "exhaustive"
            )
        report[str(order)] = dict(stats)
    return report


def extra_challenge():
    """Post-hoc stress test of one additional probe, not a release certificate."""
    anchor = STATES[0]
    report = {}
    for mode in ("persistent_exception", "isolated_exception"):
        n = detected = 0
        expected = 0.0
        for width in (2, 3):
            for trigger in combinations(range(1, len(anchor)), width):
                changes = {s: {i for i, v in enumerate(s) if anchor[i] != v} for s in STATES}
                forbidden = {
                    s
                    for s, diff in changes.items()
                    if (set(trigger) <= diff if mode == "persistent_exception" else set(trigger) == diff)
                }
                success = {s for s in STATES if s[0] == anchor[0]} - forbidden
                test = _sandbox(success)
                rows = collect(PREVIEW, test(anchor), test)
                rule = infer(PREVIEW, rows).rule
                if rule is None:
                    raise RuntimeError("Unexpected ambiguity in the stress fixture")
                seen = {r.state for r in rows}
                # Selection sees only the fitted rule and the distance from the witness.
                pool = [
                    s
                    for s in STATES
                    if s not in seen
                    and recommend(PREVIEW, dict(zip(PREVIEW.names, s)), ALL_GRANTED, [rule]).action
                ]
                farthest = max(pool, key=lambda s: len(changes[s]))
                n += 1
                detected += int(test(farthest).verified is False)
                # Exact expectation for a uniform single draw, no sampled performance claim.
                expected += sum(s not in success for s in pool) / len(pool)
        report[mode] = {
            "n": n,
            "farthest_detected": detected,
            "uniform_expected_detected": round(expected, 5),
        }
    return report


def experiment(*, seed=SEED):
    """Fixed common evaluation states, including all abstentions and failures."""
    rng = Random(seed)
    totals = {
        k: Counter()
        for k in (
            "copy",
            "passive_shortest",
            "passive_unique",
            "single_per_field",
            "active_unique",
            "known_contract",
        )
    }
    checks = Counter()
    n = positives = configurations = 0
    for width in range(1, 4):
        for keys in combinations(range(6), width):
            configurations += 1
            anchor = rng.choice(STATES)
            target = tuple((PREVIEW.names[i], anchor[i]) for i in keys)
            success = {s for s in STATES if all(s[i] == anchor[i] for i in keys)}
            test = _sandbox(success)
            witness = test(anchor)
            active = collect(PREVIEW, witness, test)
            short = collect(PREVIEW, witness, test, first_only=True)
            random_states = rng.sample([s for s in STATES if s != anchor], 8)
            passive = (witness, *(test(s) for s in random_states))
            excluded = {r.state for r in (*active, *passive)}
            excluded.update(rng.sample([s for s in STATES if s not in excluded], 17 - len(excluded)))
            holdout = [s for s in STATES if s not in excluded]
            n += len(holdout)
            positives += sum(s in success for s in holdout)
            fits = {
                "passive_shortest": infer(PREVIEW, passive, shortest=True),
                "passive_unique": infer(PREVIEW, passive),
                "single_per_field": infer(PREVIEW, short),
                "active_unique": infer(PREVIEW, active),
            }
            active_rule = fits["active_unique"].rule
            checks["boundary_n"] += 25
            checks["uncertainty_n"] += 4
            if active_rule is not None:
                tested, passed, rejected = _boundary(active, active_rule)
                if tested != 25:
                    raise RuntimeError("Unexpected boundary test count")
                checks["boundary_pass"] += passed
                checks["uncertainty_pass"] += sum(rejected.values())
            copied = {r.state for r in active if r.verified}
            for method, stats in totals.items():
                fit = fits.get(method)
                if fit is not None:
                    stats["proposed"] += int(fit.rule is not None)
                    stats["ambiguous"] += int(fit.consistent > 1)
                    stats["exact"] += int(fit.rule is not None and fit.rule.when == target)
                tp = fp = 0
                for state in holdout:
                    if method == "known_contract":
                        yes = state in success
                    elif method == "copy":
                        yes = state in copied
                    else:
                        rules = [fit.rule] if fit.rule else []
                        yes = (
                            recommend(PREVIEW, dict(zip(PREVIEW.names, state)), ALL_GRANTED, rules).action
                            is not None
                        )
                    tp += int(yes and state in success)
                    fp += int(yes and state not in success)
                stats["correct_suggestions"] += tp
                stats["wrong_suggestions"] += fp
    methods = {k: {**v, "missed": positives - v["correct_suggestions"]} for k, v in totals.items()}
    return {
        "schema": "relay.induction.v1",
        "seed": seed,
        "configurations": configurations,
        "states_per_configuration": len(STATES),
        "held_out": n,
        "eligible": positives,
        "ineligible": n - positives,
        "methods": methods,
        "checks": dict(checks),
        "hidden_interactions": _interactions(),
    }


if __name__ == "__main__":
    print(json.dumps(experiment(), indent=2, allow_nan=False))
