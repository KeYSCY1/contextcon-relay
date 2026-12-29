"""Compare SQL replays and optionally read a synthetic review artifact across Meko agents."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from relay.cloud import discover, read_snapshot
from relay.experience import approved_examples
from relay.ledger import Store
from relay.meko import MekoError
from relay.release import build_report, checksum, encoded, local_report, remote_check
from tools.check_ledger import temporary_postgres


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pg-bin", type=Path, help="Validate with an isolated temporary loopback Postgres")
    p.add_argument("--out", type=Path, help="New output file for this public aggregate")
    m = p.add_mutually_exclusive_group()
    m.add_argument(
        "--put", action="store_true", help="Save and verify one reviewed numeric report in Meko Cloud"
    )
    m.add_argument("--get", action="store_true", help="Only read and verify the existing review artifact")
    args = p.parse_args()
    if args.out and args.out.exists():
        p.error("Use a new output path")
    cloud = args.put or args.get
    data = {"report": local_report(), "stores": ["sqlite"]}
    if args.pg_bin:
        # Launch and stop the temporary test cluster before any network calls.
        with TemporaryDirectory() as folder:
            path = Path(folder)
            with temporary_postgres(args.pg_bin, path) as (dsn, version):
                other = build_report(approved_examples(), Store(path / "unused", dsn=dsn))
        if encoded(other) != encoded(data["report"]):
            raise RuntimeError("Postgres review does not match SQLite")
        data["stores"].append("postgres")
        print("Postgres and SQLite match")
    snapshot = None
    if cloud:
        client = discover(timeout=7, budget=4, attempts=5)
        try:
            cards, _ = read_snapshot(client)
            with TemporaryDirectory() as folder:
                snapshot = build_report(cards, Store(Path(folder) / "sample.sqlite3"))
            if snapshot != data["report"]:
                raise RuntimeError("Local package and actual snapshot differ")
            data["meko"] = remote_check(client, snapshot, upload=args.put)
            print("Cross-agent artifact matched", data["meko"]["bytes"], "bytes")
        finally:
            print("Tool attempts", dict(client.calls))
            client.close()
    print("SHA-256", checksum(encoded(data["report"])))
    print("Test ledger", data["report"]["sql"])
    if args.out:
        with args.out.open("x", encoding="utf-8") as file:
            json.dump(data, file, indent=2)
            file.write("\n")


if __name__ == "__main__":
    try:
        main()
    except MekoError as err:
        raise SystemExit("Cloud report stopped: " + err.code) from None
