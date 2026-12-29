"""Small SQL audit ledger for Relay's synthetic runs. No raw request/result archive."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class LedgerError(RuntimeError):
    """An operational error with a non-sensitive, display-safe message."""


# A run is inserted once, with all of its steps in the same transaction. SQL
# stays identical between SQLite and PostgreSQL apart from bound placeholders.
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS relay_runs (
        run_id TEXT PRIMARY KEY NOT NULL,
        ticket TEXT NOT NULL, mode TEXT NOT NULL, backend TEXT NOT NULL,
        created_at TEXT NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL,
        used TEXT, revision TEXT, verified INTEGER NOT NULL CHECK (verified IN (0,1)),
        steps INTEGER NOT NULL, writes INTEGER NOT NULL, ms DOUBLE PRECISION NOT NULL,
        input BIGINT NOT NULL, output BIGINT NOT NULL, calls INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS relay_steps (
        run_id TEXT NOT NULL REFERENCES relay_runs(run_id), step INTEGER NOT NULL,
        actor TEXT NOT NULL, action TEXT NOT NULL, verdict TEXT NOT NULL,
        evidence TEXT NOT NULL, ms DOUBLE PRECISION NOT NULL,
        PRIMARY KEY(run_id, step)
    )""",
    """CREATE INDEX IF NOT EXISTS relay_runs_order
       ON relay_runs(created_at DESC, run_id DESC)""",
)
_COLUMNS = (
    "run_id",
    "ticket",
    "mode",
    "backend",
    "created_at",
    "status",
    "reason",
    "used",
    "revision",
    "verified",
    "steps",
    "writes",
    "ms",
    "input",
    "output",
    "calls",
)
_NAMES = ", ".join(_COLUMNS)
_INSERT = (
    f"INSERT INTO relay_runs ({_NAMES}) VALUES ({','.join('?' for _ in _COLUMNS)}) "
    "ON CONFLICT(run_id) DO NOTHING"
)
_INSERT_STEP = """INSERT INTO relay_steps (run_id,step,actor,action,verdict,evidence,ms)
                  VALUES (?,?,?,?,?,?,?)"""

# Store categorical values as well as field names by allowlist. A caller might
# otherwise smuggle a message, address or tenant ID through a known field.
_STATUS = """verified_repair verified_resume already_healthy blocked clarify scope_guidance
             delivery_handoff inconclusive scheduled_effect escalate model_error"""
_REASON = """no_move which_feature which_workspace choose_workspace wrong_scope paid seat
             report_access unknown_job already_queued pause_reason owner connection fresh
             enabled audience_ok cached_csv incomplete future not_in_plan unsupported_fault
             changed verification_failed next_slot exported available specialist budget
             out_of_scope account_changed no_authoritative_grant proof_required unsafe_resume
             model_error read_only wrong_target confirm_delivery confirm_action invalid_slot"""
_CONDITIONS = (
    """scope paid seat report_access move_requested cached_csv connector
                 has_more source active_csv truncated event_conflict job owner fresh connection
                 enabled audience_ok sent different_request """
    + _REASON
)
_CARDS = "pages events digest"
_BACKENDS = "local meko snapshot"
_ACTIONS = (
    "triage consent search account ledger schedule evaluate choose resync resume probe verify disposition"
)
_MODES = "guarded baseline vanilla bm25 hybrid short batch sop compact rules no_cards llm"
_REVISION = re.compile(r"[0-9a-f]{12}")
_RUN_ID = re.compile(
    r"(?:[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}|"
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}|"
    r"r(?:un)?-?[0-9]{1,9})"
)
_TICKET = re.compile(r"[A-Z]{1,2}[0-9]{2,4}")
_ENUMS = {
    "triage": {"intent": "export digest move clarify", "method": "model lexical scope"},
    "consent": {"action": "resync resume verify", "method": "model lexical scope"},
    "search": {
        "backend": _BACKENDS,
        "method": "hybrid bm25 context_search knowledgebase_search snapshot skipped",
        "band": "high mid medium low",
    },
    "account": {
        "scope": "matched different selectable unknown",
        "connector": "legacy legacy-last-event-wins current-v3 fixed-v2 scheduler",
    },
    "ledger": {"source": "out_of_scope timeout complete invalid_pagination invalid_effective_date"},
    "schedule": {"job": "unknown active five_errors owner_paused"},
    "evaluate": {"card": _CARDS},
    "choose": {"tool": "ledger schedule resync resume handoff"},
    "resync": {"receipt": "accepted blocked", "reason": _REASON},
    "resume": {"receipt": "accepted blocked", "reason": _REASON},
    "probe": {"test": "export_probe"},
    "verify": {"test": "next_sandbox_slot original_export"},
    "disposition": {"status": _STATUS, "reason": _REASON, "used": _CARDS},
}
_BOOLS = {
    "consent": "granted operator",
    "account": "paid payment_confirmed subscription_active seat report_access cached_csv has_more scheduled",
    "ledger": "active_csv event_conflict truncated",
    "schedule": "owner fresh connection enabled audience_ok sent",
    "evaluate": "eligible",
    "resync": "duplicate",
    "resume": "duplicate",
    "probe": "verified",
    "verify": "verified",
}
_CONTROLS = {
    "http": 200,
    "unseated_member_http": 403,
    "neighbor_on_request_http": 403,
    "requester_on_neighbor_http": 403,
    "neighbor_own_http": 200,
}


def is_trace_category(group: str, value: object) -> bool:
    """Shared allowlist for SQL projection and the outbound Meko summary."""
    vocabulary = {
        "status": _STATUS,
        "reason": _REASON,
        "action": _ACTIONS,
        "intent": _ENUMS["triage"]["intent"],
        "card": _CARDS,
    }
    return type(value) is str and value in vocabulary[group].split()


def _enum(value, allowed, default="other"):
    return value if type(value) is str and value in allowed.split() else default


def _count(value):
    return value if type(value) is int and 0 <= value <= 1_000_000_000 else 0


def _ms(value):
    if type(value) in (float, int) and 0 <= value <= 86_400_000 and math.isfinite(value):
        return round(float(value), 3)
    return 0.0


def _evidence(action: str, d: dict) -> dict:
    # Do not serialize the original dictionary, even transiently or in a fallback.
    evidence = {
        k: d[k] for k, choices in _ENUMS.get(action, {}).items() if _enum(d.get(k), choices, None) is not None
    }
    for k in _BOOLS.get(action, "").split():
        if type(d.get(k)) is bool or (k in d and d[k] is None):
            evidence[k] = d[k]
    if action == "search" and isinstance(d.get("matches"), list):
        evidence["matches"] = list(dict.fromkeys(c for c in d["matches"] if _enum(c, _CARDS, None)))
    if action == "evaluate":
        if isinstance(d.get("rejected_by"), list):
            evidence["rejected_by"] = list(
                dict.fromkeys(k for k in d["rejected_by"] if _enum(k, _CONDITIONS, None))
            )
        value = d.get("revision")
        if "card" in evidence and type(value) is str and _REVISION.fullmatch(value):
            evidence["revision"] = value
    if action == "ledger" and isinstance(d.get("pages"), list):
        evidence["pages_read"] = len(d["pages"])
    if action in ("verify", "probe"):
        for k in _CONTROLS:
            if type(d.get(k)) is int and d[k] in (200, 403):
                evidence[k] = d[k]
        if type(d.get("queued")) is int and 0 <= d["queued"] <= 100:
            evidence["queued"] = d["queued"]
    return evidence


def _verdict(action: str, detail: dict) -> str:
    if action in ("resume", "resync"):
        return {"accepted": "accepted", "blocked": "rejected"}.get(detail.get("receipt"), "unknown")
    if action in ("evaluate", "verify", "probe", "consent"):
        key = {"evaluate": "eligible", "verify": "verified", "probe": "verified", "consent": "granted"}[
            action
        ]
        return {True: "accepted", False: "rejected"}.get(detail.get(key), "unknown")
    if action == "disposition":
        return detail.get("status", "unknown")
    return "observed"


def _steps(trace):
    rows = []
    for step, event in enumerate(trace, 1):
        action = _enum(event.get("action"), _ACTIONS)
        actor = _enum(event.get("actor"), "intake diagnostic customer expert")
        raw = event.get("detail")
        detail = _evidence(action, raw if isinstance(raw, dict) else {})
        rows.append(
            {
                "step": step,
                "actor": actor,
                "action": action,
                "verdict": _verdict(action, detail),
                "detail": detail,
                "ms": _ms(event.get("ms")),
            }
        )
    return rows


def _verified(status, writes, trace):
    # A mutation acknowledgement, a pre-existing working export or a successful
    # retrieval alone is not a recovered case. Require the post-write user test.
    expected = {"verified_repair": "resync", "verified_resume": "resume"}.get(status)
    mutations = [s for s in trace if s["action"] in ("resync", "resume")]
    checks = [s for s in trace if s["action"] == "verify"]
    if not expected or writes != 1 or len(mutations) != 1 or not checks:
        return False
    write, check = mutations[0], checks[-1]
    if (
        write["action"] != expected
        or write["verdict"] != "accepted"
        or write["actor"] != "diagnostic"
        or write["detail"].get("duplicate") is True
        or write["step"] >= check["step"]
        or check["actor"] != "customer"
        or check["verdict"] != "accepted"
    ):
        return False
    # Older runs predate consent events. When present, do not credit a write
    # which was denied, approved for a different action or authorized too late.
    consent = [s for s in trace if s["action"] == "consent"]
    if consent:
        grant = consent[-1]
        if (
            grant["actor"] != "intake"
            or grant["verdict"] != "accepted"
            or grant["step"] >= write["step"]
            or grant["detail"].get("action") != expected
        ):
            return False
    before = {s["action"]: s["detail"] for s in trace if s["step"] < write["step"]}
    account = before.get("account", {})
    if account.get("scope") != "matched" or not all(
        account.get(k) is True for k in ("paid", "seat", "report_access")
    ):
        return False
    d = check["detail"]
    if status == "verified_resume":
        schedule = before.get("schedule", {})
        return (
            schedule.get("job") == "five_errors"
            and schedule.get("sent") is False
            and all(
                schedule.get(k) is True for k in ("owner", "connection", "fresh", "enabled", "audience_ok")
            )
            and d.get("test") == "next_sandbox_slot"
            and d.get("queued") == 1
        )
    ledger = before.get("ledger", {})
    return (
        ledger.get("source") == "complete"
        and ledger.get("active_csv") is True
        and d.get("test") == "original_export"
        and all(d.get(k) == v for k, v in _CONTROLS.items())
    )


def _project(run_id, ticket, mode, result):
    if type(run_id) is not str or not _RUN_ID.fullmatch(run_id):
        raise ValueError("Expected a locally generated run identifier")
    if type(ticket) is not str or not _TICKET.fullmatch(ticket):
        ticket = "CUSTOM"
    steps = _steps(result["trace"])
    evidence = [x["detail"] for x in steps if x["action"] == "search"]
    source = next((d["backend"] for d in evidence if "backend" in d), "unknown")
    used = _enum(result.get("used"), _CARDS, None)
    status = _enum(result.get("status"), _STATUS)
    revision = next(
        (
            x["detail"]["revision"]
            for x in steps
            if x["action"] == "evaluate"
            and x["verdict"] == "accepted"
            and x["detail"].get("card") == used
            and "revision" in x["detail"]
        ),
        None,
    )
    metrics = result["metrics"]
    writes = _count(metrics.get("writes"))
    row = (
        run_id,
        ticket,
        _enum(mode, _MODES),
        _enum(result.get("backend"), _BACKENDS, source),
        datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        status,
        _enum(result.get("reason"), _REASON),
        used,
        revision,
        int(_verified(status, writes, steps)),
        _count(metrics.get("steps")),
        writes,
        _ms(metrics.get("ms")),
        _count(metrics.get("input")),
        _count(metrics.get("output")),
        _count(metrics.get("calls")),
    )
    return row, steps


def _view(row):
    result = dict(zip(_COLUMNS, row, strict=True))
    result["verified"] = bool(result["verified"])
    result["tokens"] = result["input"] + result["output"]
    return result


class Store:
    """Connection per operation, compatible with a threaded HTTP server."""

    def __init__(self, path: Path, *, dsn: str | None = None):
        if dsn is not None and (not isinstance(dsn, str) or not dsn.strip()):
            raise LedgerError("Missing Postgres connection settings")
        self.backend = "postgres" if dsn is not None else "sqlite"
        self._path, self._dsn = Path(path), dsn
        if self.backend == "sqlite":
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                raise LedgerError("Cannot create ledger directory") from None
        with self._transaction() as db:
            for statement in _SCHEMA:
                db.execute(statement)

    @contextmanager
    def _transaction(self):
        if self.backend == "postgres":
            try:
                import psycopg
            except ImportError:
                raise LedgerError("Postgres requires psycopg 3") from None
        try:
            if self.backend == "postgres":
                with psycopg.connect(self._dsn, connect_timeout=6) as connection:
                    yield connection
            else:
                connection = sqlite3.connect(self._path, timeout=10)
                try:
                    connection.execute("PRAGMA foreign_keys = ON")
                    with connection:
                        yield connection
                finally:
                    connection.close()
        except Exception:
            # Driver diagnostics can include host, user, password or query arguments.
            raise LedgerError("Ledger transaction failed") from None

    def _sql(self, statement: str) -> str:
        return statement.replace("?", "%s") if self.backend == "postgres" else statement

    def record(self, run_id: str, ticket: str, mode: str, result: dict) -> None:
        row, steps = _project(run_id, ticket, mode, result)
        with self._transaction() as db:
            if db.execute(self._sql(_INSERT), row).rowcount == 0:
                return  # first committed snapshot wins, including concurrent retries
            db.cursor().executemany(
                self._sql(_INSERT_STEP),
                [
                    (
                        run_id,
                        step["step"],
                        step["actor"],
                        step["action"],
                        step["verdict"],
                        json.dumps(step["detail"], separators=(",", ":"), sort_keys=True),
                        step["ms"],
                    )
                    for step in steps
                ],
            )

    def recent(self, limit: int = 20) -> list[dict]:
        if type(limit) is not int or not 0 <= limit <= 500:
            raise ValueError("Ledger limit must be an integer from 0 to 500")
        sql = f"SELECT {_NAMES} FROM relay_runs ORDER BY created_at DESC, run_id DESC LIMIT ?"
        with self._transaction() as db:
            return [_view(row) for row in db.execute(self._sql(sql), (limit,)).fetchall()]

    def detail(self, run_id: str) -> dict:
        with self._transaction() as db:
            row = db.execute(
                self._sql(f"SELECT {_NAMES} FROM relay_runs WHERE run_id=?"), (run_id,)
            ).fetchone()
            if row is None:
                return {}
            result = _view(row)
            steps = db.execute(
                self._sql(
                    "SELECT step,actor,action,verdict,evidence,ms FROM relay_steps WHERE run_id=? ORDER BY step"
                ),
                (run_id,),
            ).fetchall()
            result["trace"] = [
                {
                    "step": n,
                    "actor": actor,
                    "action": op,
                    "verdict": decision,
                    "detail": json.loads(evidence),
                    "ms": ms,
                }
                for n, actor, op, decision, evidence, ms in steps
            ]
            return result

    def summary(self) -> dict:
        sql = """SELECT COUNT(*), SUM(verified),
                    SUM(CASE WHEN verified=1 AND used IS NOT NULL AND revision IS NOT NULL
                        THEN 1 ELSE 0 END),
                    SUM(CASE WHEN status='blocked' THEN 1 ELSE 0 END),
                    SUM(CASE WHEN status='escalate' THEN 1 ELSE 0 END),
                    SUM(steps), SUM(writes), SUM(input + output), AVG(ms), AVG(steps)
                 FROM relay_runs"""
        names = ("runs", "verified", "reused", "blocked", "escalated", "steps", "writes", "tokens")
        with self._transaction() as db:
            row = db.execute(sql).fetchone()
            return {
                **dict(zip(names, (int(x or 0) for x in row[:8]), strict=True)),
                "avg_ms": round(float(row[8] or 0), 3),
                "avg_steps": round(float(row[9] or 0), 3),
                "store": self.backend,
            }
