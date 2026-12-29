"""Opt-in Meko Cloud check. No network, credentials or .env access by default."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from relay.meko import MekoClient, MekoError

CORE = (
    "conversation_create",
    "conversation_add_message",
    "context_search",
    "memory_add",
    "memory_promote",
    "knowledgebase_search",
)
OPTIONAL = (
    "track_token_usage",
    "memory_get_by_id",
    "memory_get_all",
    "selflearning_status",
    "selflearning_shortfalls",
    "selflearning_query_log",
    "selflearning_verify",
    "artifact_put",
    "artifact_get",
)
QUERY = "Why would a paid workspace still see an upgrade prompt during CSV export?"


def _client(path: Path | None, *, budget: int) -> MekoClient:
    if path is None:
        return MekoClient.from_env(max_calls=budget)
    # Use one source for both values. No expansion, shell execution or fallback to
    # an ambient account in case only one of the two values is supplied.
    values = {}
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if not sep or name.strip() not in ("MEKO_API_KEY", "MEKO_DATAPACK_ID"):
                continue
            value = value.strip()
            if len(value) >= 2 and value[:1] in ("'", '"') and value[0] == value[-1]:
                value = value[1:-1]
            values[name.strip()] = value
    except (OSError, ValueError):
        raise MekoError("env_file_error") from None
    return MekoClient(values.get("MEKO_API_KEY", ""), values.get("MEKO_DATAPACK_ID", ""), max_calls=budget)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--discover", action="store_true", help="Authenticate and list supported tools only.")
    mode.add_argument(
        "--smoke-search",
        action="store_true",
        help="Create one synthetic conversation, then perform one metered knowledge search.",
    )
    parser.add_argument(
        "--env-file", type=Path, help="Use an explicit file instead of the process environment."
    )
    args = parser.parse_args(argv)
    if not (args.discover or args.smoke_search):
        print("Offline plan only. No key read and no requests sent. Use --help for opt-in checks.")
        return 0

    report: dict = {"mode": "smoke-search" if args.smoke_search else "discover"}
    try:
        client = _client(args.env_file, budget=2 if args.smoke_search else 0)
        tools = client.tools()
        report.update(
            {
                "protocol": client.protocol_version,
                "missing_core": [name for name in CORE if name not in tools],
                "available_optional": [name for name in OPTIONAL if name in tools],
                "tool_count": len(tools),
            }
        )
        if args.smoke_search:
            if "conversation_create" not in tools or "context_search" not in tools:
                raise MekoError("tool_unavailable")
            agent = "relay-check"
            cid = client.conversation(agent, f"check-{uuid.uuid4().hex}", "Synthetic CSV export check")
            hits = client.search(QUERY, agent, cid, limit=2)
            report.update({"knowledge_hits": len(hits), "tool_attempts": dict(client.calls)})
    except MekoError as err:
        report["error"] = err.code
        print(json.dumps(report))
        return 1
    print(json.dumps(report))
    return 0 if not report["missing_core"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
