"""A reviewer accepts a principle or returns it. The pack is validated only when every principle is accepted."""

from __future__ import annotations

ACCEPTED = "accepted"
RETURNED = "returned"


def pack_is_validated(orders: list[int], decisions: dict[int, str]) -> bool:
    """True only when the pack has principles and each one has been accepted."""
    if not orders:
        return False
    return all(decisions.get(order) == ACCEPTED for order in orders)
