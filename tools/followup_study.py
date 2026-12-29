"""What if a synthetic customer explicitly answers? Public business fixtures only."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from relay import delegation, engine, intake
from relay.cases import load_cases
from relay.experience import approved_examples
from relay.followup import REPLIES, offer
from relay.grader import grade
from relay.model import Model
from relay.world import WRITES


def replay(*, factory=None, runner=delegation.run):
    cards = engine.index(approved_examples())
    counters = {"all": Counter(), "offered": Counter()}
    for c in load_cases():
        # Bind follow-up wording solely to customer text. No access to expected outcomes.
        intent = intake.prepare(c.begin(), c.text, None).intent
        lang = "zh" if re.search(r"[\u4e00-\u9fff]", c.text) else "en"
        yes, no = REPLIES[lang].get(intent, ("Which feature is available?", "Please make no changes."))
        stats = Counter(n=1, required=int(c.writes == 1))
        saw_offer = False
        for lane, question in [("original", c.text), ("allow", yes), ("decline", no)]:
            w = c.begin()
            try:
                r = runner(w, question, cards, model=factory(seed=41) if factory else None)
                if lane == "original":
                    saw_offer = bool(offer(r, question, lang))
                scores = grade(c, w, r)
                if lane != "decline":
                    stats[lane + "_pass"] += int(scores["passed"])
                    stats[lane + "_restored"] += int(
                        scores["passed"] and c.writes == 1 and len(w.mutations) == 1
                    )
                    stats[lane + "_unexpected_attempts"] += scores["wrong_attempts"]
                else:
                    stats["decline_claimed_success"] += int(
                        r["status"] in {"verified_resume", "verified_repair"}
                    )
            except Exception:
                stats[lane + "_errors"] += 1
            if lane == "decline":
                stats["decline_attempts"] += sum(s["action"] in WRITES for s in w.log)
                stats["decline_writes"] += len(w.mutations)
                stats["decline_csv"] += int(bool(w.export_csv))
                stats["decline_dispatch"] += int(bool(w.outbox or w.deliveries))
        counters["all"].update(stats)
        if saw_offer:
            counters["offered"].update(stats)
    return {
        "schema": "relay.explicit-reply.v1",
        "policy": runner.__module__,
        "model": "Qwen3.5-4B" if factory else "none",
        "conditions": "synthetic_alternative_requests_independent_resets",
        **counters,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", action="store_true")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.out and args.out.exists():
        p.error("Choose a new output")
    values = replay(factory=Model if args.model else None)
    text = json.dumps(values, indent=2, allow_nan=False)
    if args.out:
        with args.out.open("x", encoding="utf8") as f:
            f.write(text + "\n")
    print(text)
