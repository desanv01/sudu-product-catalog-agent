"""Checkpointed catalog state and the pure shortlist reducer."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain.agents import AgentState


class ShortlistItem(TypedDict):
    product_id: str
    code: str
    name: str
    quantity: int
    unit_price: str | None
    currency: str


class ShortlistReplacement(TypedDict):
    replace: list[ShortlistItem]


def add_shortlist_items(
    current: list[ShortlistItem] | None,
    update: list[ShortlistItem] | ShortlistReplacement | None,
) -> list[ShortlistItem]:
    """Merge quantities by ID. An explicit replacement may be empty to reset."""
    if update is None:
        return []
    existing = [] if isinstance(update, dict) else current or []
    additions = update["replace"] if isinstance(update, dict) else update
    by_id = {item["product_id"]: item.copy() for item in existing}
    for item in additions:
        previous = by_id.get(item["product_id"])
        quantity = item["quantity"] + (previous["quantity"] if previous else 0)
        by_id[item["product_id"]] = {**item, "quantity": quantity}
    return list(by_id.values())


class PendingChoice(TypedDict):
    options: tuple[dict[str, Any], ...]
    question: str
    offered_turn: str | None


class PendingLine(TypedDict):
    quantity: int
    product_id: str | None
    choice: PendingChoice | None


class PendingBatch(TypedDict):
    request_id: str
    origin_turn: str
    lines: tuple[PendingLine, ...]
    verified_turn: str | None
    verified_product_id: str | None


class CatalogState(AgentState, total=False):
    selected_product: dict[str, Any] | None
    pending_choices: PendingChoice | None
    pending_batch: PendingBatch | None
    shortlist: Annotated[list[ShortlistItem] | None, add_shortlist_items]
    # Request ID -> (originating human message ID, committing human message ID).
    applied_requests: dict[str, tuple[str, str]]
