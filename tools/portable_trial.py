"""Local default, optional one-shot promotion and read-only lesson retrieval."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from relay import portable as exchange
from relay.cloud import discover, timestamp
from relay.meko import MekoError


def test_readers(client, *, root=exchange.STATE):
    """Predeclared two fresh readers. Never replace a failed run."""
    started = timestamp()
    rows = []
    seen_conversations: set[str] = set()
    for agent, lang in (("relay-brook", "en"), ("relay-fern", "zh")):
        row = {"lang": lang, "complete": False}
        try:
            result = exchange.live_transfer(
                client, agent=agent, lang=lang, root=root, seen_conversations=seen_conversations
            )
            row.update(
                complete=True,
                method=result["evidence"]["method"],
                validation_only_pair=True,
                counts=result["verification"],
                outcomes=[v["status"] for v in result["transfer"].values()],
            )
        except MekoError as err:
            row["failure"] = err.code
        except (OSError, TypeError, ValueError, RuntimeError, KeyError, IndexError):
            row["failure"] = "unverified"
        rows.append(row)
    return {
        "schema": "relay.preview.transfer.v2",
        "distinct_reader_sessions": len(seen_conversations),
        "publisher_excluded": True,
        "digest": exchange.PACKAGE,
        "started": started,
        "finished": timestamp(),
        "readers": len(rows),
        "completed": sum(r["complete"] for r in rows),
        "attempts": dict(client.calls),
        "results": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--stage", action="store_true", help="Upload the reviewed artifact and private candidate once"
    )
    mode.add_argument(
        "--share", action="store_true", help="Permanently promote only the approved private candidate"
    )
    mode.add_argument(
        "--read", action="store_true", help="Two fresh Meko sessions retrieve the shared version"
    )
    parser.add_argument("--confirm-text", help="SHA-256 of the exact lesson after human review")
    parser.add_argument("--out", type=Path, help="New aggregate file for --read")
    args = parser.parse_args()
    expected = hashlib.sha256(exchange.TEXT.encode("utf8")).hexdigest()
    if args.out and (not args.read or args.out.exists()):
        parser.error("Use a new output with --read")
    if args.stage or args.share:
        if args.confirm_text != expected:
            parser.error(
                "Review the exact text, obtain approval, and pass --confirm-text with the approved hash"
            )
    elif args.confirm_text:
        parser.error("Confirmation applies only to --stage or --share")
    elif not args.read:
        raw = exchange.materialize()
        print("Local rehearsal only. No network.")
        print(exchange.TEXT)
        print("Lesson SHA-256", expected)
        print("Artifact bytes", len(raw))
        print("Artifact SHA-256", hashlib.sha256(raw).hexdigest())
        print("Exact synthetic artifact")
        print(raw.decode("utf8"))
        print("Verified local copy", exchange.verify_outcomes(exchange.decode(raw)))
        return
    client = discover(timeout=12, budget=10, attempts=4)
    try:
        if args.read:
            result = test_readers(client)
            if args.out:
                with args.out.open("x", encoding="utf8") as file:
                    file.write(json.dumps(result, indent=2, allow_nan=False) + "\n")
            print("Completed", result["completed"], "of", result["readers"])
            if result["completed"] != result["readers"]:
                raise SystemExit(2)
        else:
            action = exchange.stage if args.stage else exchange.promote
            print(action(client, confirmation=args.confirm_text))
    finally:
        print("Attempted tools", dict(client.calls))
        client.close()


if __name__ == "__main__":
    try:
        main()
    except MekoError as err:
        raise SystemExit("Cloud verification stopped: " + err.code) from None
