"""Capture a real synthetic demonstration. No private IDs or raw MCP results to the client."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from relay.cloud import STORE, discover
from relay.demo import memory_lesson, story
from relay.desk import Desk
from relay.ledger import Store
from relay.meko import MekoError
from relay.model import ModelError


def capture(desk: Desk):
    result = desk.process({"id": "P01", "backend": "meko", "model": True, "broad": True})
    search = result["trace"][1]["detail"]
    logged = result.get("logging", {})
    check = desk.store.detail(result["run_id"])
    if (
        result["used"] != "pages"
        or not logged.get("saved")
        or not logged.get("usage_recorded")
        or not check["verified"]
        or check["revision"] != memory_lesson("pages")["digest"][:12]
        or search["backend"] != "meko"
        or not result["csv"]
    ):
        raise RuntimeError("Demo did not meet its acceptance criteria")
    del result["run_id"], result["remaining"]
    result["recorded_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result["message"] = story("P01").text
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", action="store_true", help="Use one live Meko synthetic ticket")
    p.add_argument("--out", type=Path, default=STORE / "demo-capture.json")
    args = p.parse_args()
    if not args.live:
        print("No network calls. Set --live to use the dedicated project datapack.")
    elif args.out.exists():
        p.error("Choose a fresh output path")
    else:
        try:
            data = capture(
                Desk(
                    Store(STORE / "capture.sqlite3"),
                    max_live=1,
                    client_factory=lambda **kw: discover(**kw, attempts=5),
                )
            )
            args.out.write_text(json.dumps(data, indent=2), encoding="utf8")
            print(data["status"], data["trace"][1]["detail"], data["metrics"])
        except (MekoError, ModelError, RuntimeError) as error:
            raise SystemExit(str(error)) from None
