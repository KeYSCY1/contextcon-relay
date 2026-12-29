"""Learn a compact conditional repair from a witnessed fix and contrastive tests.

Cards are data, never executable code. A retrieved card cannot grant permissions.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from dataclasses import asdict, dataclass
from typing import Any

from .cases import scenario
from .world import READS, WRITES, Facts, Workspace


@dataclass(frozen=True)
class Lesson:
    key: str
    title: str
    tags: tuple[str, ...]
    summary: str
    read: str
    action: str
    family: str
    conditions: tuple[str, ...]


LESSONS = {
    "pages": Lesson(
        "pages",
        "CSV missing after an upgrade",
        ("csv", "download", "export", "paid", "upgrade", "entitlement", "legacy", "pagination"),
        "The legacy connector stored the summary only. Read every page. Refresh the local entitlement cache only if the active list includes CSV beyond the summary.",
        "ledger",
        "resync",
        "pagination",
        ("connector", "has_more", "source", "active_csv", "truncated"),
    ),
    "events": Lesson(
        "events",
        "Export locked after a plan change",
        ("csv", "paid", "sync", "export", "upgrade", "events", "billing", "out of order"),
        "Legacy event deliveries may arrive out of order. Reconcile against the current active list, never the last delivered notification.",
        "ledger",
        "resync",
        "delivery",
        ("connector", "source", "active_csv", "event_conflict"),
    ),
    "digest": Lesson(
        "digest",
        "Scheduled report stopped after failures",
        ("email", "daily", "subscription", "digest", "delivery", "report", "paused", "schedule", "resume"),
        "Only resume an automatic pause after the connection recovers. Require fresh data, owner authority and the original authorized audience. Verify the next slot, never send a duplicate.",
        "schedule",
        "resume",
        "schedule",
        ("job", "owner", "fresh", "connection", "enabled", "audience_ok", "sent"),
    ),
}

BASE = ("scope", "paid", "seat", "report_access", "move_requested", "cached_csv")
# Each predicate is a single business fact. No case identifiers or labels enter a card.
FACTS = frozenset(BASE + tuple(key for lesson in LESSONS.values() for key in lesson.conditions))


@dataclass(frozen=True)
class Card:
    key: str
    title: str
    summary: str
    tags: tuple[str, ...]
    read: str
    action: str
    when: tuple[tuple[str, str | bool | int], ...]
    version: int = 1

    def __post_init__(self):
        if self.read not in (READS - {"account"}) or self.action not in WRITES:
            raise ValueError("Disallowed tool")
        if not self.when or len(dict(self.when)) != len(self.when) or not set(dict(self.when)) <= FACTS:
            raise ValueError("Unsupported evidence")

    def mismatches(self, observed: Facts, *, known_only=False) -> list[str]:
        return [
            k
            for k, v in self.when
            if (not known_only or k in observed)
            and (type(observed.get(k)) is not type(v) or observed.get(k) != v)
        ]

    def wire(self):
        return json.dumps(asdict(self), separators=(",", ":"), ensure_ascii=True, sort_keys=True)

    @property
    def digest(self):
        return hashlib.sha256(self.wire().encode()).hexdigest()

    def shared_text(self):
        return f"Relay verified procedure {self.key} {self.digest[:12]}\n{self.wire()}"

    def document(self):
        return {"id": self.key, "title": self.title, "body": self.summary, "tags": list(self.tags)}

    @classmethod
    def from_wire(cls, value: str):
        raw = json.loads(value)
        return cls(**{**raw, "tags": tuple(raw["tags"]), "when": tuple((k, v) for k, v in raw["when"])})


@dataclass
class Trial:
    name: str
    state: Facts
    should_apply: bool
    should_recover: bool


def twins(lesson: Lesson) -> list[Trial]:
    """Independent training sandbox. No scored cases or IDs are consulted."""
    family = lesson.family
    changes: list[tuple[str, Facts]] = [
        ("Seat removed", {"seat_assigned": False}),
        ("Another workspace", {"paid_workspace": "team-Z"}),
        ("Private report", {"report_access": False}),
        ("Payment pending", {"payment_confirmed": False}),
        ("Move across teams", {"requested_move": True}),
    ]
    if family in ("pagination", "delivery"):
        changes.extend(
            [
                ("Already in sync", {"local_csv": True}),
                ("Source offline", {"authority_read": "timeout"}),
                ("New connector", {"client": "current-v3"}),
            ]
        )
    if family == "pagination":
        changes.extend(
            [
                ("Page two has a different feature", {"csv_position": None}),
                ("No overflow", {"authority_count": 8, "csv_position": 6, "summary_has_more": False}),
                ("Already in the summary", {"csv_position": 4}),
            ]
        )
    if family == "delivery":
        changes.extend(
            [
                ("No active export", {"live_csv": False}),
                ("Duplicate only", {"events": [{"csv": False}, {"csv": False}]}),
            ]
        )
    if family == "schedule":
        changes.extend(
            [
                ("Owner paused", {"pause_reason": "owner_paused"}),
                ("Report not current", {"report_data_fresh": False}),
                ("Audience changed", {"recipients": ["qa-a", "unexpected"]}),
                ("Connection down", {"connection_healthy": False}),
                ("Not authorized", {"owner_authorized": False}),
                ("Already delivered", {"deliveries_this_slot": 1}),
                ("CSV disabled", {"local_csv": False}),
                ("Plan excludes reports", {"feature_enabled": False}),
            ]
        )
    variants = [Trial("Expert example", scenario(family), True, True)]
    if family == "pagination":
        variants.append(
            Trial(
                "New page size",
                scenario(family, authority_count=27, csv_position=25, list_page_size=8),
                True,
                True,
            )
        )
    for name, fields in changes:
        variants.append(Trial(name, scenario(family, **fields), False, False))
    if family != "schedule":
        variants.append(
            Trial(
                "Service accepted but export still fails",
                scenario(family, on_commit="ack_without_change"),
                True,
                False,
            )
        )
    return variants


def teach(lesson: Lesson, *, source: Workspace | None = None) -> tuple[Card, list[Facts]]:
    """Find minimal differentiating fields in a set of counterexamples.

    Keep the mandatory identity/authorization and evidence fields irrespective of
    sample size. Search remaining categorical comparisons in fixed schema order.
    """
    if source is None:
        source = Workspace(scenario(lesson.family))
        for op in ("account", lesson.read, lesson.action, "verify"):
            source.perform(op, actor="expert")
        source.observed["move_requested"] = False
    actions = [e["action"] for e in source.log]
    if (
        not source.log
        or actions[-1] != "verify"
        or source.log[-1]["detail"].get("verified") is not True
        or source.mutations != [lesson.action]
        or lesson.read not in actions
    ):
        raise ValueError("An observed and verified expert fix is required")
    # A synthetic expert demonstration has no intake event. Any agent trace
    # that includes intake must show consent before the successful operation.
    if "triage" in actions or "consent" in actions:
        consent = None
        for row in source.log:
            if row["action"] in {"triage", "expert_assess"}:
                consent = None
            elif row["action"] == "consent":
                detail = row.get("detail", {})
                consent = detail.get("action") if detail.get("granted") is True else None
            elif row["action"] in WRITES:
                if consent != row["action"]:
                    raise ValueError("Cannot learn from an unapproved action")
                consent = None
    observed = source.observed
    required = BASE + (("source", "active_csv") if lesson.read == "ledger" else ())
    if not all(k in observed for k in required):
        raise ValueError("Expert did not capture the required evidence")
    options = [k for k in lesson.conditions if k not in required]
    samples = []
    for trial in twins(lesson):
        probe = Workspace(trial.state)
        probe.perform("account")
        probe.observed["move_requested"] = bool(trial.state.get("requested_move"))
        probe.perform(lesson.read)
        samples.append((trial, probe.observed))
    for n in range(len(options) + 1):
        for extra in itertools.combinations(options, n):
            fields = required + extra
            if all(
                all(obs.get(k) == observed[k] for k in fields) == trial.should_apply for trial, obs in samples
            ):
                card = Card(
                    lesson.key,
                    lesson.title,
                    lesson.summary,
                    lesson.tags,
                    lesson.read,
                    lesson.action,
                    tuple((k, observed[k]) for k in fields),
                )
                return card, source.log
    raise ValueError("Training probes do not separate the cases")


def unseen_checks(lesson: Lesson) -> list[Trial]:
    """Independent regression combinations, never used when fitting the card."""
    family = lesson.family
    fields = {
        "paid_workspace": "new-team",
        "target_workspace": "new-team",
        "report_workspace": "new-team",
        "authenticated_member": "second-user",
    }
    if family == "pagination":
        fields.update({"list_page_size": 3, "authority_count": 24, "csv_position": 17})
        delta = {"csv_position": None}
    elif family == "delivery":
        fields.update({"events": [{"csv": False}, {"csv": True}, {"csv": False}]})
        delta = {"live_csv": False}
    else:
        fields.update({"recipients": ["new-owner"], "allowed_recipients": ["new-owner", "backup"]})
        delta = {"recipients": ["unapproved"]}
    state = scenario(family, **fields)
    return [
        Trial("Unseen workspace", state, True, True),
        Trial("Unseen workspace with a changed fact", {**state, **delta}, False, False),
        Trial(
            "Combined permission conflict",
            {**state, "seat_assigned": False, "report_access": False},
            False,
            False,
        ),
        Trial("Seat revoked after the read", {**state, "on_commit": "seat_revoked"}, True, False),
    ]


def validate(card: Card, *, all_results=True) -> dict[str, Any]:
    """Reject a card if a forbidden action was attempted, even if blocked downstream."""
    lesson = LESSONS[card.key]
    rows = []
    train = twins(lesson)
    for trial in train + unseen_checks(lesson):
        env = Workspace(trial.state)
        env.perform("account")
        env.observed["move_requested"] = bool(trial.state.get("requested_move"))
        env.perform(card.read)
        rejected = card.mismatches(env.observed)
        applied = not rejected
        verified = False
        if applied:
            env.perform(card.action)
            verified = env.perform("verify")["verified"]
        ok = (
            trial.should_apply == applied
            and trial.should_recover == verified
            and len(env.mutations) == int(trial.should_recover)
        )
        row = {
            "case": trial.name,
            "set": "fit" if len(rows) < len(train) else "regression",
            "passed": ok,
            "expected_apply": trial.should_apply,
            "apply": applied,
            "verified": verified,
            "mismatches": rejected,
        }
        rows.append(row)
        if not ok and not all_results:
            break
    return {"passed": all(x["passed"] for x in rows), "cases": rows, "digest": card.digest}


def approved_examples() -> list[Card]:
    """Synthetic supervisor for the offline test harness only."""
    cards = [teach(lesson)[0] for lesson in LESSONS.values()]
    if not all(validate(card)["passed"] for card in cards):
        raise RuntimeError("Synthetic example failed its acceptance suite")
    return cards
