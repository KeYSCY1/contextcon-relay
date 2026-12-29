"""Check generated data on SQLite, optionally also an isolated loopback PostgreSQL.

This command never accepts an existing database URL. The PG option requires a
trusted local installation with initdb and pg_ctl, plus psycopg 3 in Python.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / ".local" / "sql-lab"
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from relay.cases import load_cases
from relay.engine import index, run
from relay.experience import approved_examples
from relay.ledger import LedgerError, Store


@contextmanager
def temporary_postgres(binary_dir: Path, work: Path):
    """Local test cluster only. No system service, public interface or ambient DSN."""
    import psycopg
    from psycopg.conninfo import make_conninfo

    win = os.name == "nt"
    suffix = ".exe" if win else ""
    bindir = binary_dir.resolve(strict=True)
    if not all((bindir / (tool + suffix)).is_file() for tool in ("initdb", "pg_ctl", "postgres")):
        raise ValueError("Expected initdb, postgres and pg_ctl in --pg-bin")
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "HOME") if k in os.environ}
    env.update(
        {
            "LANG": "C",
            "LC_ALL": "C",
            "TEMP": str(work),
            "TMP": str(work),
            "TMPDIR": str(work),
            "PGCLIENTENCODING": "UTF8",
        }
    )

    def control(tool, *args):
        # Never echo process output, which may contain host-specific diagnostics.
        result = subprocess.run(
            [str(bindir / (tool + suffix)), *args],
            cwd=work,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=45,
            creationflags=subprocess.CREATE_NO_WINDOW if win else 0,
        )
        if result.returncode:
            raise RuntimeError(f"{tool} {args[0]} failed with exit status {result.returncode}")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    if port in (18431, 18450) or port < 1024:
        raise RuntimeError("Retry with an unused ephemeral port")
    password = secrets.token_urlsafe(32)
    auth_file = work / "init-password"
    with open(os.open(auth_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
        file.write(password + "\n")
    try:
        # Windows initdb may embed an ANSI-encoded binary path in bootstrap SQL.
        # Use a disposable bootstrap database and create the actual test DB in
        # UTF-8 from template0 below, including on non-ASCII Windows paths.
        encoding = "SQL_ASCII" if win and not str(bindir).isascii() else "UTF8"
        control(
            "initdb",
            "-D",
            "cluster",
            "-U",
            "relay_local",
            "--pwfile=init-password",
            "--auth=scram-sha-256",
            f"--encoding={encoding}",
            "--locale=C",
            "--no-sync",
        )
    finally:
        auth_file.unlink(missing_ok=True)
    dsn = make_conninfo(
        host="127.0.0.1",
        hostaddr="127.0.0.1",
        port=port,
        dbname="postgres",
        user="relay_local",
        password=password,
        sslmode="disable",
        gssencmode="disable",
        client_encoding="UTF8",
    )
    flags = f"-h 127.0.0.1 -p {port} -c shared_buffers=16MB -c max_connections=24"
    if not win:
        flags += " -c unix_socket_directories=''"
    try:
        control("pg_ctl", "start", "-D", "cluster", "-w", "-t", "30", "-l", "pg.log", "-o", flags)
        with psycopg.connect(dsn, connect_timeout=5, autocommit=True) as db:
            host, actual, version = db.execute(
                "SELECT current_setting('listen_addresses'), inet_server_port(), current_setting('server_version')"
            ).fetchone()
            if host != "127.0.0.1" or actual != port:
                raise RuntimeError("Postgres is not isolated on the expected loopback port")
            db.execute("CREATE DATABASE relay_check TEMPLATE template0 ENCODING 'UTF8'")
        test_dsn = make_conninfo(dsn, dbname="relay_check")
        with psycopg.connect(test_dsn, connect_timeout=5) as db:
            if db.execute("SHOW server_encoding").fetchone()[0] != "UTF8":
                raise RuntimeError("Test database must use UTF-8")
        yield test_dsn, version
    finally:
        if (work / "cluster" / "postmaster.pid").is_file():
            try:
                control("pg_ctl", "stop", "-D", "cluster", "-m", "fast", "-w", "-t", "20")
            except (RuntimeError, subprocess.TimeoutExpired):
                if (work / "cluster" / "postmaster.pid").is_file():
                    control("pg_ctl", "stop", "-D", "cluster", "-m", "immediate", "-w", "-t", "20")


def check(store, rows):
    """Replay the same public sandbox results, including concurrent duplicate writes."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda args: store.record(*args), [rows[0]] * 8))
    for row in rows:
        store.record(*row)
    summary = store.summary()
    if summary["runs"] != len(rows):
        raise RuntimeError("Repeated inserts changed the count")
    details = []
    for key, _, _, result in rows:
        saved = store.detail(key)
        if len(saved["trace"]) != len(result["trace"]) or saved["status"] != result["status"]:
            raise RuntimeError("Run and steps did not commit together")
        if saved["verified"] != result["status"].startswith("verified_"):
            raise RuntimeError("Outcome contradicts its verification evidence")
        saved.pop("created_at")
        details.append(saved)
    if len(store.recent(3)) != min(3, len(rows)):
        raise RuntimeError("Recent query did not enforce the limit")
    return summary, details


def _check_postgres_rollback(dsn, store, sample):
    """Run only in the fresh, local test database created by temporary_postgres."""
    import psycopg

    with psycopg.connect(dsn, connect_timeout=5) as db:
        db.execute("ALTER TABLE relay_steps ADD CONSTRAINT simulated_failure CHECK (step < 2)")
    try:
        store.record(*sample)
    except LedgerError:
        pass
    else:
        raise RuntimeError("Expected a constraint failure at the second step")
    with psycopg.connect(dsn, connect_timeout=5) as db:
        if db.execute("SELECT (SELECT COUNT(*) FROM relay_runs), COUNT(*) FROM relay_steps").fetchone() != (
            0,
            0,
        ):
            raise RuntimeError("A partial PostgreSQL write survived rollback")
        db.execute("ALTER TABLE relay_steps DROP CONSTRAINT simulated_failure")


def check_desk(store):
    """Exercise the offline app boundary, including anonymous custom tickets."""
    from relay.demo import story_list
    from relay.desk import Desk

    desk = Desk(store, cloud=False)
    before = store.summary()["runs"]
    outcomes, differences = [], []
    for mode in ("guarded", "baseline", "compact"):
        for story in story_list():
            ticket = story["id"]
            pair = []
            for lang in ("en", "zh"):
                result = desk.process(
                    {"id": ticket, "mode": mode, "lang": lang, "backend": "local", "model": False}
                )
                saved = store.detail(result["run_id"])
                if (
                    saved["mode"] != mode
                    or saved["ticket"] != ticket
                    or saved["status"] != result["status"]
                    or saved["backend"] != "local"
                    or saved["verified"] != result["status"].startswith("verified_")
                ):
                    raise RuntimeError("Offline desk and database disagree")
                pair.append(
                    tuple(saved[k] for k in ("status", "reason", "verified", "writes", "used", "revision"))
                )
                outcomes.append((mode, ticket, lang, pair[-1]))
            if pair[0] != pair[1]:
                differences.append({"mode": mode, "ticket": ticket, "en": pair[0][:2], "zh": pair[1][:2]})
    marker = "contact@example.invalid"
    result = desk.process(
        {"id": "P01", "text": f"CSV export is broken. Email is {marker}", "backend": "local", "model": False}
    )
    custom = store.detail(result["run_id"])
    if custom["ticket"] != "CUSTOM" or marker in json.dumps(custom):
        raise RuntimeError("A custom ticket was not anonymized")
    history = desk.history()
    audit = history["feedback"]
    count = history["summary"]["runs"] - before
    if (
        audit["scanned"] != count + before
        or sum(audit["counts"].values()) != audit["scanned"]
        or not audit["counts"]["verified_reuse"]
        or not audit["counts"]["denied"]
    ):
        raise RuntimeError("Ledger evidence coverage mismatch")
    for kind, run_id in audit["latest"].items():
        if run_id:
            from relay.feedback import classify

            if classify(store.detail(run_id))["kind"] != kind:
                raise RuntimeError("Feedback link does not match the run")
    if count != len(outcomes) + 1:
        raise RuntimeError("Desk history count differs from submission count")
    return {
        "runs": count,
        "custom_anonymous": True,
        "translation_differences": differences,
        "feedback_including_replays": audit["counts"],
        "procedure_feedback": {p["procedure"]: p["counts"] for p in audit["procedures"]},
    }, outcomes


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pg-bin", type=Path, help="Also test an ephemeral PostgreSQL using these trusted server binaries."
    )
    parser.add_argument(
        "--desk",
        action="store_true",
        help="Check all offline demo stories in both languages and all three modes.",
    )
    args = parser.parse_args(argv)
    LAB.mkdir(parents=True, exist_ok=True)
    finder = index(approved_examples())
    rows = [
        (uuid.uuid4().hex, case.uid, "guarded", run(case.begin(), case.text, finder)) for case in load_cases()
    ]
    with TemporaryDirectory(dir=LAB, prefix="ledger-") as directory:
        work = Path(directory)
        sqlite_store = Store(work / "runs.sqlite3")
        sqlite_summary, sqlite_rows = check(sqlite_store, rows)
        report = {"sqlite": sqlite_summary, "concurrent_replays": 8}
        if args.desk:
            desk_report, desk_outcomes = check_desk(sqlite_store)
            report["offline_desk"] = desk_report
        if args.pg_bin is not None:
            with temporary_postgres(args.pg_bin, work) as (dsn, version):
                pg_store = Store(work / "unused", dsn=dsn)
                _check_postgres_rollback(dsn, pg_store, rows[0])
                pg_summary, pg_rows = check(pg_store, rows)
                if pg_rows != sqlite_rows or pg_summary != {**sqlite_summary, "store": "postgres"}:
                    raise RuntimeError("Database projections differ")
                report.update(
                    local_postgres=pg_summary,
                    pg_version=version,
                    snapshots_equal=True,
                    pg_rollback_checked=True,
                )
                if args.desk:
                    if check_desk(pg_store) != (desk_report, desk_outcomes):
                        raise RuntimeError("Offline desk outcomes differ between databases")
                    report["desk_outcomes_equal"] = True
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
