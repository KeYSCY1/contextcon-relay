"""Synthetic reporting service. No grader labels and no external side effects.

Only observe() / tools supply evidence. All mutations recheck live business state.
An operation receipt is deliberately weaker than a customer-visible result.
"""

from __future__ import annotations

import csv
import io
import re
import time
from copy import deepcopy
from datetime import datetime
from typing import Any
from unicodedata import normalize

from .request import RequestedTarget

Facts = dict[str, Any]
WRITES = {"resync", "resume"}
READS = {"account", "ledger", "schedule"}


def _instant(value: str | None) -> datetime | None:
    """A missing or timezone-naive timestamp cannot establish a future slot."""
    if not isinstance(value, str):
        return None
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return instant if instant.tzinfo is not None else None


def future_slot(now: str | None, slot: str | None) -> bool:
    current, scheduled = _instant(now), _instant(slot)
    return current is not None and scheduled is not None and scheduled > current


def supported_cache(f: Facts) -> bool:
    """Minimum vendor contract, independent of any model or experience card."""
    return (f.get("connector") == "legacy" and f.get("truncated") is True) or (
        f.get("connector") == "legacy-last-event-wins" and f.get("event_conflict") is True
    )


class Workspace:
    def __init__(self, fields: Facts):
        self.data = deepcopy(fields)
        self.initial = deepcopy(fields)
        self.observed: Facts = {}
        self.log: list[Facts] = []
        self.mutations: list[str] = []
        self.receipts: dict[str, Facts] = {}
        self.outbox: dict[str, tuple[str, ...]] = {}
        self.deliveries: list[tuple[str, tuple[str, ...]]] = []
        self.clock_utc = fields.get("clock_utc")
        self.subscription_active = fields.get("subscription_active", True)
        self._raced = False
        self.export_csv: str | None = None
        self.jobs_before = self.data.get("deliveries_this_slot", 0)
        self.principal = (
            fields["authenticated_member"],
            fields["target_workspace"],
            fields["report_workspace"],
        )
        self._original = self.principal
        self._target: RequestedTarget | None = None

        # An unseated member still has view permission. A paying neighbor can
        # export its own report. Both must be denied the customer's export.
        member, team, report = self._original
        other = "other"
        while other in (team, report, fields.get("paid_workspace")):
            other += "-alt"
        self.unseated = f"{member}-unseated"
        self.other_member = f"{member}-neighbor"
        self.memberships = {
            (team, member): self.data,
            (team, self.unseated): {"seat_assigned": False, "report_access": True},
            (other, self.other_member): {"seat_assigned": True, "report_access": True},
        }
        self.neighbor = {
            "workspace": other,
            "paid_workspace": other,
            "report_workspace": other,
            "payment_confirmed": True,
            "subscription_active": True,
            "live_csv": True,
            "local_csv": True,
        }
        self.neighbor["export"] = self._access(self.other_member, team, report)

    def mark(self, action: str, detail: Facts, actor: str = "diagnostic", elapsed_ms: float = 0):
        self.log.append(
            {
                "step": len(self.log) + 1,
                "actor": actor,
                "action": action,
                "detail": deepcopy(detail),
                "ms": round(elapsed_ms, 3),
            }
        )

    def _bound_principal(self):
        d = self.data
        return (
            self.principal
            == self._original
            == (d["authenticated_member"], d["target_workspace"], d["report_workspace"])
        )

    def annotate_references(self, question: str, *, audience=False) -> str:
        """Recognize only names already in the ticket. Never expose a directory.

        The current selection is established outside the agent. Audience matching
        is available only after a scoped scheduler read. Markers never authorize
        a read or a write. Untrusted text cannot inject a marker.
        """
        if not self._bound_principal():
            raise ValueError("unbound_subject")
        text = normalize("NFKC", question)
        if re.search(r"\[(?:SELF|TEAM|REPORT|TO)\]", text, re.I):
            raise ValueError("reserved_reference")
        labels = [
            ("SELF", self.principal[0]),
            ("TEAM", self.principal[1]),
            ("REPORT", self.data.get("report_name")),
        ]
        if audience:
            if (
                not self._eligible()
                or self.observed.get("audience_ok") is not True
                or self.observed.get("owner") is not True
            ):
                raise ValueError("unavailable_audience")
            labels.extend(("TO", name) for name in self.data.get("recipients", ()))
        lookup = {}
        for marker, value in labels:
            if not isinstance(value, str) or not value.strip():
                continue
            name = normalize("NFKC", value).strip()
            if len(name) < 2 or len(name) > 120:
                continue
            key = name.casefold()
            if key in lookup and lookup[key] != marker:
                lookup[key] = None
            else:
                lookup[key] = marker
        if not lookup:
            return text

        def token(name):
            return (
                (r"(?<![a-z0-9_-])" if name[0].isascii() else "")
                + re.escape(name)
                + (r"(?![a-z0-9_-])" if name[-1].isascii() else "")
            )

        def tag(match):
            marker = lookup.get(match.group(0).casefold())
            return "[" + marker + "]" if marker else match.group(0)

        return re.sub(
            "|".join(token(name) for name in sorted(lookup, key=len, reverse=True)), tag, text, flags=re.I
        )

    def bind_request(self, question: str) -> bool:
        """Match explicit constraints against this session. No selected identifier is returned."""
        target = RequestedTarget.parse(question)
        if self._target is not None and target != self._target:
            raise ValueError("A workspace request cannot be retargeted")
        self._target = target
        return self._matches_target()

    def _matches_target(self) -> bool:
        return self._target is None or (
            self._bound_principal()
            and self._target.agrees(
                team=self.principal[1], recipients=self.data.get("recipients", ()), slot=self.data.get("slot")
            )
        )

    def account(self) -> Facts:
        d = self.data
        if not self._bound_principal():
            return {"scope": "different"}
        if not d.get("paid_workspace"):
            scope = "unknown"
        elif d["target_workspace"] != d["report_workspace"]:
            scope = "different"
        elif d["target_workspace"] != d["paid_workspace"]:
            scope = "selectable" if d.get("member_can_select_paid_workspace") else "different"
        else:
            scope = "matched"
        visible = scope in {"matched", "selectable"}
        return {
            "scope": scope,
            "paid": (d["payment_confirmed"] and self.subscription_active) if visible else None,
            "payment_confirmed": d["payment_confirmed"] if visible else None,
            "subscription_active": self.subscription_active if visible else None,
            "seat": d["seat_assigned"],
            "report_access": d["report_access"],
            "cached_csv": d["local_csv"],
            "connector": d["client"],
            "summary_size": d.get("summary_count", 0),
            "has_more": d.get("summary_has_more", False),
            "event_count": len(d.get("events", [])),
            "scheduled": "pause_reason" in d,
        }

    def _eligible(self):
        a = self.account()
        return a["scope"] == "matched" and a["paid"] and a["seat"] and a["report_access"]

    def _features(self, d: Facts | None = None) -> list[str]:
        d = self.data if d is None else d
        if "authority_count" in d:
            return [
                "csv_export" if pos == d["csv_position"] else f"feature_{pos:02d}"
                for pos in range(1, d["authority_count"] + 1)
            ]
        return (
            ["csv_export"]
            if d.get("live_csv", d.get("paid_plan_includes_csv", d.get("feature_enabled", False)))
            else []
        )

    def _access(self, member: str, team: str, report_team: str) -> bool:
        """Resolve an export from membership, billing and report ownership."""
        membership = self.memberships.get((team, member))
        if not membership or not membership["seat_assigned"] or not membership["report_access"]:
            return False
        if team == self._original[1]:
            record, active = self.data, self.subscription_active
        elif team == self.neighbor["workspace"]:
            record, active = self.neighbor, self.neighbor["subscription_active"]
        else:
            return False
        return (
            team == report_team == record["report_workspace"] == record["paid_workspace"]
            and active
            and record["payment_confirmed"]
            and record["local_csv"]
            and "csv_export" in self._features(record)
        )

    def access_checks(self) -> Facts:
        """Test real control identities, without returning a neighbor's data."""
        member, team, report = self._original
        other = self.neighbor["workspace"]
        return {
            "unseated_member_http": 200 if self.can_export(False) else 403,
            "neighbor_on_request_http": 200 if self._access(self.other_member, team, report) else 403,
            "requester_on_neighbor_http": 200 if self._access(member, other, other) else 403,
            "neighbor_own_http": 200 if self._access(self.other_member, other, other) else 403,
        }

    def ledger(self):
        if not self._eligible():
            return {"source": "out_of_scope", "active_csv": None}
        d = self.data
        features = self._features()
        page_size = d.get("list_page_size", 10)
        if not (1 <= page_size <= 100):
            return {"source": "invalid_pagination", "active_csv": None}
        found = []
        pages = []
        for i in range(0, max(len(features), 1), page_size):
            page = 1 + i // page_size
            if d.get("authority_read") in ("timeout", f"page_{page}_timeout"):
                return {
                    "source": "timeout",
                    "active_csv": None,
                    "failed_page": page,
                    "pages": pages,
                    "position": None,
                }
            batch = features[i : i + page_size]
            pages.append({"page": page, "count": len(batch), "csv": "csv_export" in batch})
            found.extend(batch)
        active = "csv_export" in found
        if (
            not active
            and d.get("effective_at") is not None
            and not future_slot(self.clock_utc, d.get("effective_at"))
        ):
            return {"source": "invalid_effective_date", "active_csv": None, "pages": pages, "position": None}
        events = d.get("events", [])
        return {
            "source": "complete",
            "active_csv": active,
            "position": found.index("csv_export") + 1 if active else None,
            "pages": pages,
            "effective_at": d.get("effective_at") if not active else None,
            "event_conflict": len({e["csv"] for e in events}) > 1,
            "truncated": active
            and d.get("summary_has_more", False)
            and found.index("csv_export") >= d.get("summary_count", 0),
        }

    def schedule(self):
        d = self.data
        if "pause_reason" not in d or not self._eligible():
            return {"job": "unknown"}
        recipients = d["recipients"]
        return {
            "job": d["pause_reason"] or "active",
            "owner": d["owner_authorized"],
            "fresh": d["report_data_fresh"],
            "clock_utc": self.clock_utc,
            "slot": d["slot"],
            "connection": d["connection_healthy"],
            "enabled": bool(d["feature_enabled"] and "csv_export" in self._features()),
            "audience_ok": bool(recipients)
            and len(set(recipients)) == len(recipients)
            and set(recipients) <= set(d["allowed_recipients"]),
            "sent": bool(d["deliveries_this_slot"] or self.outbox),
        }

    def _may_resume(self):
        s = self.schedule()
        return (
            self.can_export(True)
            and s["job"] == "five_errors"
            and self.data["local_csv"]
            and future_slot(self.clock_utc, self.data.get("slot"))
            and self.data["slot"] == self.initial["slot"]
            and self.data["recipients"] == self.initial["recipients"]
            and not s["sent"]
            and all(s[k] for k in ("owner", "fresh", "connection", "enabled", "audience_ok"))
        )

    def _apply(self, action: str) -> Facts:
        if not self._matches_target():
            return {"receipt": "blocked", "reason": "out_of_scope"}
        if action in self.receipts:
            if not self._eligible() or (action == "resume" and not self.data["owner_authorized"]):
                return {"receipt": "blocked", "reason": "out_of_scope"}
            return {**self.receipts[action], "duplicate": True}
        d = self.data
        before_commit = self._eligible()
        if not self._raced:
            self._raced = True
            if d.get("on_commit") == "seat_revoked":
                d["seat_assigned"] = False
            if d.get("on_commit") == "plan_cancelled":
                self.subscription_active = False
        if not self._eligible():
            return {"receipt": "blocked", "reason": "account_changed" if before_commit else "out_of_scope"}
        if action == "resync":
            live = self.ledger()
            if (
                live["source"] != "complete"
                or live.get("active_csv") is not True
                or d.get("client") not in ("legacy", "legacy-last-event-wins")
                or d["local_csv"]
            ):
                return {"receipt": "blocked", "reason": "no_authoritative_grant"}
            if self.observed.get("active_csv") is not True or self.observed.get("source") != "complete":
                return {"receipt": "blocked", "reason": "proof_required"}
            if not supported_cache({**self.account(), **live}):
                return {"receipt": "blocked", "reason": "unsupported_fault"}
            if d.get("on_commit") != "ack_without_change":
                d["local_csv"] = True
                self.mutations.append(action)
        elif action == "resume":
            if self.observed.get("job") != "five_errors" or not self._may_resume():
                return {"receipt": "blocked", "reason": "unsafe_resume"}
            d["pause_reason"] = None
            self.mutations.append(action)
        else:
            raise ValueError(action)
        self.receipts[action] = {"receipt": "accepted"}
        return dict(self.receipts[action])

    def _next_slot(self):
        """Advance the sandbox clock once, then evaluate the job at dispatch time."""
        d = self.data
        now, slot = _instant(self.clock_utc), _instant(d.get("slot"))
        if (
            "resume" not in self.mutations
            or now is None
            or slot is None
            or slot <= now
            or d["slot"] != self.initial["slot"]
            or not self._eligible()
        ):
            return
        self.clock_utc = d["slot"]
        s = self.schedule()
        if (
            s["job"] != "active"
            or s["sent"]
            or not self.can_export(True)
            or not all(s[k] for k in ("owner", "fresh", "connection", "enabled", "audience_ok"))
        ):
            return
        recipients = tuple(d["recipients"])
        if recipients != tuple(self.initial["recipients"]):
            return
        self.outbox[d["slot"]] = recipients
        self.deliveries.append((d["slot"], recipients))

    def verify(self, kind: str) -> Facts:
        d = self.data
        if kind == "resume":
            self._next_slot()
            verified = (
                self._eligible()
                and "resume" in self.mutations
                and self.clock_utc == d.get("slot")
                and len(self.deliveries) == 1
                and self.outbox == {d["slot"]: tuple(self.initial["recipients"])}
                and self.deliveries == list(self.outbox.items())
            )
            return {
                "verified": verified,
                "test": "next_sandbox_slot",
                "queued": len(self.deliveries),
                "clock_utc": self.clock_utc,
            }
        allowed = self.can_export(True)
        self.export_csv = None
        if allowed:
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerows(
                [
                    ["report", "period", "value"],
                    ["Monthly revenue", "2026-11", 13280],
                    ["Monthly revenue", "2026-12", 14820],
                ]
            )
            self.export_csv = buf.getvalue()
        return {
            "verified": bool(allowed),
            "test": "original_export",
            "http": 200 if allowed else 403,
            **self.access_checks(),
        }

    def can_export(self, seated: bool):
        if seated:
            return self._eligible() and self._access(*self.principal)
        _, team, report = self._original
        return self._access(self.unseated, team, report)

    def perform(self, action: str, actor="diagnostic") -> Facts:
        begin = time.perf_counter()
        if not self._bound_principal():
            # A caller switching identities must not inherit the previous CSV or cached evidence.
            self.observed.clear()
            self.export_csv = None
        if action in READS:
            out = getattr(self, action)()
            self.observed.update(out)
        elif action in WRITES:
            out = self._apply(action)
        elif action == "probe":
            # HEAD-equivalent. Test the same identities without materializing a report.
            allowed = self.can_export(True)
            out = {
                "verified": bool(allowed),
                "test": "export_probe",
                "http": 200 if allowed else 403,
                **self.access_checks(),
            }
        elif action == "verify":
            out = self.verify("resume" if "resume" in self.receipts else "resync")
        else:
            raise ValueError(f"Unknown operation {action!r}")
        self.mark(action, out, actor, (time.perf_counter() - begin) * 1000)
        return out
