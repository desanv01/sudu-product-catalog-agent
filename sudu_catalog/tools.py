"""Four stateful tools for the catalog agent.

Agent flow (one stateful call per model response):
* search_products(query, category=None) searches for a product. Use
  get_product_details(product_id) for the selected result or a user's choice.
* For a new addition call add_to_shortlist(items=[{"query": "...", "quantity": 5}]).
  Send all lines together. Use product_id instead of query only for the
  product already selected in the conversation.
* For needs_clarification, present the options, ask the question, and wait.
  After the user's answer, call get_product_details(product_id, request_id)
  with the active request_id for a batch. Then call
  add_to_shortlist(request_id=request_id) with no items. If it asks another
  question, wait again. Only an added response means the batch was written.
* To abandon a pending batch call add_to_shortlist(request_id=..., cancel=True).
  get_shortlist(page=1) gives the overall total and the requested page.
"""

from __future__ import annotations

import asyncio
import json
import re
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from langchain.messages import AIMessage, HumanMessage, ToolMessage
from langchain.tools import BaseTool, ToolRuntime, tool
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from .state import (
    CatalogState,
    PendingBatch,
    PendingChoice,
    PendingLine,
    ShortlistItem,
    add_shortlist_items,
)

if TYPE_CHECKING:
    from .services.catalog import CatalogAdapter
    from .services.search import HybridSearch


OUTPUT_LIMIT = 2_000
PAGE_SIZE = 5
PRODUCT_ID = re.compile(r"\bP-\d+\b", re.IGNORECASE)


class AddItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: StrictInt = Field(description="Whole positive quantity requested by the user.")
    query: str | None = Field(default=None, description="The user's product name or SKU.")
    product_id: str | None = Field(default=None, description="The currently selected product ID.")


def _bounded(payload: dict[str, Any]) -> dict[str, Any]:
    if len(json.dumps(payload)) <= OUTPUT_LIMIT:
        return payload
    return _error("output_limit", "Catalog response exceeded its size limit.")


def _error(code: str, message: str) -> dict[str, Any]:
    return {"status": "error", "code": code, "message": message}


def _clip(value: str, limit: int) -> str:
    """Budget the JSON-escaped text so Unicode and quotes fit as well."""
    words = " ".join(value.split())
    clipped = words[:limit]
    if len(words) == len(clipped) and len(json.dumps(clipped)) - 2 <= limit:
        return words
    while len(json.dumps(clipped)) - 2 > limit - 3:
        clipped = clipped[:-1]
    return clipped.rstrip() + "..."


def _money(value: Any) -> str | None:
    return None if value is None else format(Decimal(str(value)), ".2f")


def _option(product: dict[str, Any]) -> dict[str, Any]:
    option = {
        "id": product["id"],
        "code": _clip(product["code"], 48),
        "name": _clip(product["name"], 75),
        "description": _clip(product.get("description") or product.get("label") or "", 100),
    }
    if "price" in product:
        option.update(price=_money(product["price"]), currency=product["currency"])
    return option


def _line(product: dict[str, Any], quantity: int) -> ShortlistItem:
    return {
        "product_id": product["id"],
        "code": _clip(product["code"], 48),
        "name": _clip(product["name"], 75),
        "quantity": quantity,
        "unit_price": _money(product.get("price")),
        "currency": product["currency"],
    }


def _current_turn(state: CatalogState) -> str | None:
    return next(
        (message.id for message in reversed(state["messages"]) if isinstance(message, HumanMessage)),
        None,
    )


def _state_error(state: CatalogState) -> dict[str, Any] | None:
    # LangGraph executes siblings against one snapshot. Require a separate
    # model response for each state update to keep the transitions ordered.
    message = state["messages"][-1]
    if isinstance(message, AIMessage) and len(message.tool_calls) > 1:
        return _error("parallel_calls", "Call stateful catalog tools one at a time.")
    if _current_turn(state) is None:
        return _error("missing_user_turn", "A user message is required.")
    return None


def _respond(runtime: ToolRuntime, payload: dict[str, Any], **update: Any) -> Command:
    return Command(
        update={
            **update,
            "messages": [
                ToolMessage(content=json.dumps(_bounded(payload)), tool_call_id=runtime.tool_call_id)
            ],
        }
    )


def _choice_payload(choice: PendingChoice) -> dict[str, Any]:
    return {
        "status": "needs_clarification",
        "options": choice["options"],
        "question": choice["question"],
    }


def _active_line(batch: PendingBatch) -> int | None:
    return next((index for index, line in enumerate(batch["lines"]) if line["choice"]), None)


def _summary(shortlist: list[ShortlistItem]) -> dict[str, Any]:
    subtotals: dict[str, Decimal] = {}
    for item in shortlist:
        subtotal = subtotals.setdefault(item["currency"], Decimal("0"))
        if item["unit_price"] is not None:
            subtotals[item["currency"]] = subtotal + Decimal(item["unit_price"]) * item["quantity"]
    if not subtotals:
        subtotals["MYR"] = Decimal("0")
    unpriced = sum(item["unit_price"] is None for item in shortlist)
    known_subtotals = {currency: _money(total) for currency, total in sorted(subtotals.items())}
    currency = next(iter(known_subtotals)) if len(known_subtotals) == 1 else None
    return {
        "currency": currency,
        "known_subtotal": known_subtotals.get(currency),
        "total": known_subtotals.get(currency) if not unpriced else None,
        "known_subtotals": known_subtotals,
        "unpriced_lines": unpriced,
        "line_count": len(shortlist),
    }


def create_tools(catalog: CatalogAdapter, search: HybridSearch) -> list[BaseTool]:
    """Create all four tools against one catalog and ranking index."""

    async def rank(query: str, category: str | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(search.search, query, category=category)

    def make_choice(result: dict[str, Any], turn: str | None = None) -> PendingChoice:
        options = []
        for candidate in result["candidates"][:5]:
            # Preview only records surfaced by ranking. Explicit user choices
            # are checked against these offered IDs before fetching details.
            product = catalog.get(candidate["id"])
            if product is None:
                continue
            option = _option(product)
            option["description"] = _clip(candidate.get("label") or option["description"], 100)
            if "score" in candidate:
                option["score"] = round(candidate["score"], 4)
            options.append(option)
        return {
            "options": tuple(options),
            "question": _clip(result.get("question") or "Which product did you mean?", 140),
            "offered_turn": turn,
        }

    @tool
    async def search_products(
        query: str, runtime: ToolRuntime, category: str | None = None
    ) -> Command | dict[str, Any]:
        """Search by product name, code or specification. Ask the user to choose if ambiguous."""
        state: CatalogState = runtime.state
        if error := _state_error(state):
            return error
        if not query.strip():
            return _error("empty_query", "Enter a product name, SKU, material or dimension.")

        result = await rank(query, category)
        # A literal ID must never fall through to a similarly spelled item.
        if PRODUCT_ID.fullmatch(query.strip()) or query.strip().isdigit():
            selected = result.get("selected_product")
            if not selected or selected["id"].casefold() != query.strip().casefold():
                result = {"status": "no_results"}
        selected_product = None
        pending_choices = None
        if result["status"] == "selected":
            selected_product = result["selected_product"]
            option = _option(selected_product)
            winner = next(
                (candidate for candidate in result["candidates"]
                 if candidate["id"] == selected_product["id"]), {}
            )
            if "score" in winner:
                option["score"] = round(winner["score"], 4)
            payload = {"status": "selected", "selected_product": option}
        elif result["status"] == "needs_clarification":
            pending_choices = make_choice(result, _current_turn(state))
            payload = _choice_payload(pending_choices)
        else:
            payload = {
                "status": "no_results",
                "message": "No matching product. Try a SKU, material or dimension.",
            }
        return _respond(
            runtime, payload, selected_product=selected_product, pending_choices=pending_choices
        )

    @tool
    def get_product_details(
        product_id: str, runtime: ToolRuntime, request_id: str | None = None
    ) -> Command | dict[str, Any]:
        """Get authoritative details for the selected product or the user's offered choice.

        Include request_id from the active batch when verifying a batch choice.
        """
        state: CatalogState = runtime.state
        if error := _state_error(state):
            return error
        turn = _current_turn(state)
        batch = state.get("pending_batch")
        line_index = None
        if request_id is not None:
            if not batch or request_id != batch["request_id"]:
                return _error("invalid_request", "Use the current pending batch request ID.")
            line_index = _active_line(batch)
            choice = batch["lines"][line_index]["choice"] if line_index is not None else None
        else:
            choice = state.get("pending_choices")

        if choice is not None:
            if product_id not in {product["id"] for product in choice["options"]}:
                return _error("unoffered_product", "Choose a product from the current options.")
            if choice["offered_turn"] in (None, turn):
                return _error("choice_required", "Ask the user to choose from the offered options.")
        elif request_id is not None or product_id != (state.get("selected_product") or {}).get("id"):
            return _error("unoffered_product", "Search for the product or choose a current option.")

        product = catalog.get(product_id)
        if product is None:
            return _error("unknown_product", "The selected product is unavailable in the catalog.")
        payload = {
            "status": "details",
            "product": {
                **_option(product),
                "description": _clip(product.get("description") or "", 1000),
                "category": _clip(product["category"], 100),
                "uom": product["uom"],
                "stock": product["stock"],
            },
        }
        if batch is not None and line_index is not None:
            lines = list(batch["lines"])
            lines[line_index] = {**lines[line_index], "product_id": product_id, "choice": None}
            payload["request_id"] = batch["request_id"]
            return _respond(
                runtime, payload, selected_product=product, pending_choices=None,
                pending_batch={
                    **batch, "lines": tuple(lines), "verified_turn": turn,
                    "verified_product_id": product_id,
                },
            )
        return _respond(runtime, payload, selected_product=product, pending_choices=None)

    @tool
    async def add_to_shortlist(
        runtime: ToolRuntime,
        items: list[AddItem] | None = None,
        request_id: str | None = None,
        cancel: bool = False,
    ) -> Command | dict[str, Any]:
        """Add user-requested items atomically. Pass all new lines together in items.

        For an ambiguous batch, wait for the user's choice and verify it with
        get_product_details first. Then pass only request_id to resume.
        Pass request_id with cancel=true to discard a pending batch.
        """
        state: CatalogState = runtime.state
        if error := _state_error(state):
            return error
        turn = _current_turn(state)
        applied = state.get("applied_requests", {})
        batch = state.get("pending_batch")
        if request_id in applied or any(turn in applied_turns for applied_turns in applied.values()):
            return _bounded({"status": "already_applied", **_summary(state.get("shortlist") or [])})
        if request_id is not None:
            if items is not None or not batch or request_id != batch["request_id"]:
                return _error("invalid_request", "Resume the pending request ID without new items.")
            if cancel:
                return _respond(runtime, {"status": "cancelled"}, pending_batch=None)
            if batch["verified_turn"] != turn:
                return _error("choice_required", "Verify the user's choice with get_product_details.")
            return finish_or_wait(runtime, batch)
        if cancel or not items:
            return _error("missing_items", "Provide the requested items or the pending request ID.")
        if batch and turn in (batch["origin_turn"], batch["verified_turn"]):
            return _error("batch_pending", "Continue the pending batch with its request ID.")
        if any(not 0 < item.quantity <= 999_999_999 for item in items):
            return _error("invalid_quantity", "Each quantity must be a positive whole number up to 999999999.")

        lines: list[PendingLine] = []
        for item in items:
            query = (item.query or "").strip()
            if bool(query) == bool(item.product_id):
                return _error("invalid_reference", "Each item needs one product query or one selected ID.")
            if item.product_id or PRODUCT_ID.search(query) or query.isdigit():
                product_id = item.product_id or query
                if product_id != (state.get("selected_product") or {}).get("id"):
                    return _error("unoffered_product", "Use a product query or the currently selected ID.")
                lines.append({"product_id": product_id, "choice": None, "quantity": item.quantity})
                continue

            result = await rank(query)
            if result["status"] == "no_results":
                return _bounded({
                    "status": "no_results",
                    "query": _clip(query, 150),
                    "message": "Try a SKU, material or dimension for this item. No items were added.",
                })
            selected = result["selected_product"] if result["status"] == "selected" else None
            lines.append({
                "product_id": selected["id"] if selected else None,
                "choice": None if selected else make_choice(result),
                "quantity": item.quantity,
            })

        batch = {
            "request_id": uuid4().hex,
            "origin_turn": turn,
            "lines": tuple(lines),
            "verified_turn": None,
            "verified_product_id": None,
        }
        return finish_or_wait(runtime, batch)

    def finish_or_wait(runtime: ToolRuntime, batch: PendingBatch) -> Command | dict[str, Any]:
        state: CatalogState = runtime.state
        turn = _current_turn(state)
        request_id = batch["request_id"]
        line_index = _active_line(batch)
        if line_index is not None:
            lines = list(batch["lines"])
            choice = {**lines[line_index]["choice"], "offered_turn": turn}
            lines[line_index] = {**lines[line_index], "choice": choice}
            return _respond(
                runtime, {
                    **_choice_payload(choice), "request_id": request_id,
                    "line": line_index + 1, "quantity": lines[line_index]["quantity"],
                },
                pending_choices=None, selected_product=None,
                pending_batch={
                    **batch, "lines": tuple(lines), "verified_turn": None,
                    "verified_product_id": None,
                },
            )

        additions = []
        products = {}
        for line in batch["lines"]:
            product = catalog.get(line["product_id"])
            if product is None:
                return _error("unknown_product", "An item is no longer available. No items were added.")
            products[product["id"]] = product
            additions.append(_line(product, line["quantity"]))
        # An uninitialized optional channel takes its first value directly.
        additions = add_shortlist_items(None, additions)
        updated = add_shortlist_items(state.get("shortlist"), additions)
        selected = products.get(batch["verified_product_id"])
        if len(products) == 1:
            selected = next(iter(products.values()))
        return _respond(
            runtime, {"status": "added", "request_id": request_id, **_summary(updated)},
            shortlist=additions, selected_product=selected, pending_choices=None, pending_batch=None,
            applied_requests={**state.get("applied_requests", {}), request_id: (batch["origin_turn"], turn)},
        )

    @tool
    def get_shortlist(runtime: ToolRuntime, page: StrictInt = 1) -> dict[str, Any]:
        """Read a page of the shortlist and the overall total. Pages start at 1."""
        shortlist = runtime.state.get("shortlist") or []
        page_count = max(1, (len(shortlist) + PAGE_SIZE - 1) // PAGE_SIZE)
        if not 1 <= page <= page_count:
            return _error("invalid_page", f"Choose a page from 1 to {page_count}.")
        offset = (page - 1) * PAGE_SIZE
        lines = [
            {
                **item,
                "line_total": _money(Decimal(item["unit_price"]) * item["quantity"])
                if item["unit_price"] is not None else None,
            }
            for item in shortlist[offset:offset + PAGE_SIZE]
        ]
        return _bounded({
            "status": "shortlist", "page": page, "page_count": page_count,
            "items": lines, **_summary(shortlist),
        })

    catalog_tools = [search_products, get_product_details, add_to_shortlist, get_shortlist]
    for catalog_tool in catalog_tools:
        catalog_tool.handle_validation_error = json.dumps(_error(
            "invalid_arguments", "Check the tool fields. Quantities and page numbers must be integers."
        ))
    return catalog_tools
