"""A single active review per edited desk ticket, shared by all local tabs."""

from __future__ import annotations

import time
from dataclasses import dataclass
from threading import Lock


class StaleReview(ValueError):
    """A new message, cancellation or timeout has superseded this confirmation."""

    def __init__(self):
        super().__init__("review_expired_or_changed")


@dataclass(eq=False)
class Edit:
    ticket: str
    signature: bytes
    reference: str | None = None
    expires: float = 0
    action: str | None = None
    checking: bool = False


class ReviewBook:
    """Only validated story IDs are accepted. Never store a customer's text."""

    def __init__(self):
        self._gate = Lock()
        self._latest: dict[str, Edit] = {}

    def _lookup(self, reference: str) -> Edit | None:
        return next((item for item in self._latest.values() if item.reference == reference), None)

    def start(self, ticket: str, signature: bytes, reference: str | None) -> Edit:
        with self._gate:
            if reference is None:
                # Supersede immediately, even when a prediction fails or returns late.
                edit = self._latest[ticket] = Edit(ticket, signature)
                return edit
            edit = self._lookup(reference)
            if edit is None or edit.checking:
                raise StaleReview()
            if ticket != edit.ticket or signature != edit.signature or edit.expires <= time.monotonic():
                del self._latest[edit.ticket]
                raise StaleReview()
            # Keep the reservation cancellable while inference and eligibility checks run.
            edit.checking = True
            return edit

    def cancel(self, reference: str) -> None:
        with self._gate:
            item = self._lookup(reference)
            if item is not None:
                del self._latest[item.ticket]

    def propose(self, edit: Edit, reference: str, action: str) -> None:
        with self._gate:
            if self._latest.get(edit.ticket) is not edit or edit.checking or edit.reference:
                raise StaleReview()
            edit.reference = reference
            edit.expires = time.monotonic() + 300
            edit.action = action

    def approve(self, edit: Edit, action: str) -> bool:
        """Final operator check immediately before the independent service checks."""
        with self._gate:
            if self._latest.get(edit.ticket) is not edit:
                raise StaleReview()
            if not edit.checking:
                return False
            del self._latest[edit.ticket]
            if edit.expires <= time.monotonic() or action != edit.action:
                raise StaleReview()
            return True

    def finish(self, edit: Edit) -> None:
        with self._gate:
            if self._latest.get(edit.ticket) is edit and (edit.checking or not edit.reference):
                del self._latest[edit.ticket]
