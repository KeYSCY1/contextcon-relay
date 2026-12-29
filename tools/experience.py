"""Stage and inspect private candidates. Approval is a separate explicit operation."""

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from relay.cloud import STORE, approve, connect, load_registry, stage, verify_review
from relay.experience import approved_examples, validate
from relay.meko import MekoError


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["dry-run", "stage", "review", "approve", "status"])
    p.add_argument("--confirm-shared", nargs="+", help="Exact SHA-256 digests from review, in order")
    args = p.parse_args()
    if args.action == "dry-run":
        for card in approved_examples():
            print(card.key, card.digest, len(validate(card)["cases"]), "local checks")
            print(card.shared_text())
        return
    client = connect(budget=10)
    try:
        record = STORE / "review.json"
        if args.action == "status":
            print("Local approval records for configured datapack:", len(load_registry(client)))
        elif args.action == "stage":
            if load_registry(client):
                raise MekoError("review_already_exists")
            stage(client, record)
            print("Staged 3 private synthetic candidates. Review before sharing.")
        elif args.action == "review":
            state, cards = verify_review(client, record)
            print(
                "Promotion removes these private memories and makes the text available to everyone in the datapack. This cannot be undone."
            )
            for card in cards:
                print(card.digest)
                print(card.shared_text())
        else:
            if not args.confirm_shared:
                p.error(
                    "Review each memory first. Supply the exact verified digests to confirm the one-way transfer into shared knowledge."
                )
            approve(client, record, confirmed=args.confirm_shared)
            print("Confirmed all promotion receipts. Check another agent's knowledge retrieval next.")
    finally:
        client.close()


if __name__ == "__main__":
    try:
        main()
    except MekoError as ex:
        raise SystemExit(f"Stopped: {ex.code}. Inspect the current state before any retry.")
