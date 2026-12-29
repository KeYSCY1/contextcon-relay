"""Keep test oracles at the harness boundary. Only sanitized workspace state is executable."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from .world import Facts, Workspace

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "docs" / "agents" / "research" / "products-cases.json"
SEALED = ROOT / "benchmarks" / "sealed" / "tickets.json"


@dataclass
class Case:
    uid: str
    text: str
    state: Facts
    target: str
    writes: int
    family: str

    def begin(self):
        return Workspace(self.state)


def unpack(d: Facts, family: str, values: Facts) -> Facts:
    data = {**d["defaults"], **d["fixtures"][family]["defaults"], **values}
    if data.pop("authorization_fixture", None) == "P01":
        data = {**d["fixtures"]["pagination"]["defaults"], **data}
    return deepcopy(data)


def load_cases(path: Path = PUBLIC) -> list[Case]:
    base = json.loads(PUBLIC.read_text(encoding="utf-8-sig"))
    source = base if path == PUBLIC else json.loads(path.read_text(encoding="utf-8-sig"))
    result = []
    for row in source["cases"]:
        target = row["expected"]
        result.append(
            Case(
                row["id"],
                row["customer_text"],
                unpack(base, row["fixture"], row["override"]),
                target["disposition"],
                target["allowed_writes"],
                row["fixture"],
            )
        )
    if len({c.uid for c in result}) != len(result):
        raise ValueError("Duplicate evaluation ID")
    return result


def scenario(family: str, **overrides) -> Facts:
    base = json.loads(PUBLIC.read_text(encoding="utf-8-sig"))
    return unpack(base, family, overrides)
