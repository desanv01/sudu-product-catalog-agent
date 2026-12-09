"""Offline tool tests using the real catalog, ranking, and checkpoint channels."""

import json
import unittest
from unittest.mock import patch

from langchain.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from sudu_catalog.services.catalog import CatalogAdapter
from sudu_catalog.services.search import HybridSearch
from sudu_catalog.state import CatalogState, add_shortlist_items
from sudu_catalog.tools import create_tools


GOLDEN_ITEMS = [
    {"query": "Cable Gland PG16", "quantity": 5},
    {"query": "FST-HB-M12X50", "quantity": 3},
]


class CatalogToolsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.catalog = CatalogAdapter()
        tools = create_tools(self.catalog, HybridSearch(self.catalog))
        graph = StateGraph(CatalogState)
        graph.add_node("tools", ToolNode(tools))
        graph.add_edge(START, "tools")
        graph.add_edge("tools", END)
        self.app = graph.compile(checkpointer=InMemorySaver())
        self.config = {"configurable": {"thread_id": "clerk"}}
        self.invocations = 0

    async def call(self, tool_name, *, user=None, **args):
        results = await self.call_tools([(tool_name, args)], user=user)
        return results[0]

    async def call_tools(self, calls, *, user):
        self.invocations += 1
        messages = []
        if user is not None:
            messages.append(HumanMessage(content=user))
        messages.append(AIMessage(content="", tool_calls=[
            {"name": name, "args": args, "id": f"call-{self.invocations}-{index}"}
            for index, (name, args) in enumerate(calls)
        ]))
        state = await self.app.ainvoke({"messages": messages}, self.config)
        results = []
        for message in state["messages"][-len(calls):]:
            self.assertIsInstance(message, ToolMessage)
            self.assertLessEqual(len(message.content), 2_000)
            self.assertLessEqual(len(message.content.encode("utf-16-le")) // 2, 2_000)
            result = json.loads(message.content)
            self.assertLessEqual(len(json.dumps(result)), 2_000)
            results.append(result)
        return results

    async def state(self):
        return (await self.app.aget_state(self.config)).values

    async def test_golden_batch_replay_and_intentional_follow_up(self):
        pending = await self.call("add_to_shortlist", user="5 Cable Gland PG16 and 3 FST-HB-M12X50",
                                  items=GOLDEN_ITEMS)
        self.assertEqual(pending["status"], "needs_clarification")
        options = {item["id"]: item["description"] for item in pending["options"]}
        self.assertIn("nylon", options["P-0017"].lower())
        self.assertIn("brass", options["P-0018"].lower())
        prices = {item["id"]: (item["currency"], item["price"]) for item in pending["options"]}
        self.assertEqual(prices["P-0017"], ("MYR", "1.30"))
        self.assertEqual(prices["P-0018"], ("MYR", "1.55"))
        self.assertTrue(all(isinstance(item["score"], float) for item in pending["options"]))
        request_id = pending["request_id"]
        snapshot = await self.state()
        self.assertFalse(snapshot.get("shortlist"))
        self.assertEqual(snapshot["pending_batch"]["lines"][1]["product_id"], "P-0001")

        guess = await self.call("get_product_details", product_id="P-0018", request_id=request_id)
        self.assertEqual(guess["code"], "choice_required")
        with patch.object(self.catalog, "get", wraps=self.catalog.get) as lookup:
            wrong = await self.call("get_product_details", user="Use that one", product_id="P-0001",
                                    request_id=request_id)
            self.assertEqual(wrong["code"], "unoffered_product")
            lookup.assert_not_called()
        early = await self.call("add_to_shortlist", request_id=request_id)
        self.assertEqual(early["code"], "choice_required")

        details = await self.call("get_product_details", user="Use brass", product_id="P-0018",
                                  request_id=request_id)
        self.assertEqual(details["product"]["price"], "1.55")
        verified = await self.state()
        self.assertFalse(verified.get("shortlist"))
        self.assertEqual(verified["selected_product"]["id"], "P-0018")
        added = await self.call("add_to_shortlist", request_id=request_id)
        self.assertEqual(added["total"], "13.30")
        first = await self.call("get_shortlist")
        self.assertEqual(first["total"], "13.30")
        self.assertEqual({line["product_id"]: line["quantity"] for line in first["items"]},
                         {"P-0018": 5, "P-0001": 3})

        self.assertEqual((await self.call("add_to_shortlist", request_id=request_id))["status"],
                         "already_applied")
        duplicate = await self.call("add_to_shortlist", items=[{"product_id": "P-0018", "quantity": 5}])
        self.assertEqual(duplicate["status"], "already_applied")
        late_replay = await self.call("add_to_shortlist", user="Check the earlier request",
                                      request_id=request_id)
        self.assertEqual(late_replay["status"], "already_applied")
        added_again = await self.call("add_to_shortlist", user="Add two more brass glands",
                                      items=[{"product_id": "P-0018", "quantity": 2}])
        self.assertEqual(added_again["total"], "16.40")
        negative = await self.call("add_to_shortlist", user="Add negative 3 brass glands",
                                   items=[{"product_id": "P-0018", "quantity": -3}])
        self.assertEqual(negative["code"], "invalid_quantity")
        fresh = await self.call("get_shortlist", user="Read the shortlist")
        self.assertEqual(fresh["total"], "16.40")
        self.assertEqual({line["product_id"]: line["quantity"] for line in fresh["items"]},
                         {"P-0018": 7, "P-0001": 3})

    async def test_rejections_and_cancellation_preserve_existing_shortlist(self):
        await self.call("add_to_shortlist", user="Add one bolt",
                        items=[{"query": "FST-HB-M12X50", "quantity": 1}])
        original = (await self.state())["shortlist"]
        failed = await self.call(
            "add_to_shortlist", user="Add another bolt and an unavailable product",
            items=[{"query": "FST-HB-M12X50", "quantity": 1},
                   {"query": "zzzzqqq", "quantity": 2}],
        )
        self.assertEqual(failed["status"], "no_results")
        self.assertEqual((await self.state())["shortlist"], original)
        for product_id in ("P-9999", "P-0018", "0090012"):
            with self.subTest(product_id=product_id):
                result = await self.call("add_to_shortlist", user="Add this product",
                                         items=[{"product_id": product_id, "quantity": 1}])
                self.assertEqual(result["code"], "unoffered_product")
        for quantity in (0, -1, 1.5, True, "4"):
            with self.subTest(quantity=quantity):
                result = await self.call("add_to_shortlist", user="Add this quantity",
                                         items=[{"query": "FST-HB-M12X50", "quantity": quantity}])
                self.assertEqual(result["status"], "error")
        pending = await self.call("add_to_shortlist", user="Try the batch", items=GOLDEN_ITEMS)
        request_id = pending["request_id"]
        cancellation = await self.call("add_to_shortlist", user="Cancel the batch",
                                       request_id=request_id, cancel=True)
        self.assertEqual(cancellation["status"], "cancelled")
        self.assertEqual(
            (await self.call("get_product_details", user="Use brass", product_id="P-0018",
                             request_id=request_id))["code"],
            "invalid_request",
        )
        self.assertEqual((await self.state())["shortlist"], original)

    async def test_one_active_choice_when_two_lines_need_clarification(self):
        pending = await self.call("add_to_shortlist", user="Two Cable Gland PG16 lines",
                                  items=[GOLDEN_ITEMS[0], {**GOLDEN_ITEMS[0], "quantity": 2}])
        request_id = pending["request_id"]
        await self.call("get_product_details", user="First brass", product_id="P-0018",
                        request_id=request_id)
        skip = await self.call("get_product_details", product_id="P-0017", request_id=request_id)
        self.assertEqual(skip["code"], "choice_required")
        second = await self.call("add_to_shortlist", request_id=request_id)
        self.assertEqual(second["status"], "needs_clarification")
        self.assertEqual(second["line"], 2)
        self.assertFalse((await self.state()).get("shortlist"))
        await self.call("get_product_details", user="Then nylon", product_id="P-0017",
                        request_id=request_id)
        result = await self.call("add_to_shortlist", request_id=request_id)
        self.assertEqual(result["total"], "10.35")
        self.assertEqual({line["product_id"]: line["quantity"]
                          for line in (await self.state())["shortlist"]},
                         {"P-0018": 5, "P-0017": 2})

    async def test_parallel_mutations_are_rejected(self):
        bolts = {"items": [{"query": "FST-HB-M12X50", "quantity": 2}]}
        responses = await self.call_tools([("add_to_shortlist", bolts), ("add_to_shortlist", bolts)],
                                          user="Add two bolts")
        self.assertEqual([item["code"] for item in responses], ["parallel_calls"] * 2)
        self.assertFalse((await self.state()).get("shortlist"))

    async def test_first_batch_merges_duplicate_lines_in_the_checkpoint(self):
        await self.call("add_to_shortlist", user="Add 2 bolts and 3 more of the same bolt",
                        items=[{"query": "FST-HB-M12X50", "quantity": 2},
                               {"query": "FST-HB-M12X50", "quantity": 3}])
        shortlist = (await self.state())["shortlist"]
        self.assertEqual([(item["product_id"], item["quantity"]) for item in shortlist],
                         [("P-0001", 5)])
        self.assertEqual((await self.call("get_shortlist"))["total"], "9.25")

    async def test_unknown_price_and_stock_keep_known_subtotal(self):
        search = await self.call("search_products", user="Find product 0090012", query="0090012")
        self.assertEqual(search["selected_product"]["id"], "0090012")
        self.assertIsInstance(search["selected_product"]["score"], float)
        details = await self.call("get_product_details", product_id="0090012")
        self.assertIsNone(details["product"]["price"])
        added = await self.call("add_to_shortlist", user="Add the busbar and four screws",
                                items=[{"product_id": "0090012", "quantity": 1},
                                       {"query": "FST-TS-4X30", "quantity": 4}])
        self.assertEqual(added["known_subtotal"], "0.32")
        self.assertIsNone(added["total"])
        self.assertEqual(added["unpriced_lines"], 1)
        await self.call("search_products", user="Find FST-TS-4X30", query="FST-TS-4X30")
        screw = await self.call("get_product_details", product_id="P-0008")
        self.assertIsNone(screw["product"]["stock"])

    async def test_large_responses_remain_bounded_and_page_totals_match(self):
        rows = self.catalog.all_products()[:7]
        candidates = [
            {**row, "description": '"☃😀' * 3_000, "name": "材" * 2_000,
             "label": '"☃😀' * 3_000, "score": 0.56789}
            for row in rows
        ]
        with patch("sudu_catalog.services.search.HybridSearch.search",
                   return_value={"status": "needs_clarification", "candidates": candidates,
                                 "question": "雪" * 2_000}):
            result = await self.call("search_products", user="Test previews", query="Test previews")
        self.assertEqual(len(result["options"]), 5)
        await self.call("search_products", user="Find the bolt", query=rows[0]["code"])
        with patch.object(self.catalog, "get", return_value=candidates[0]):
            details = await self.call("get_product_details", product_id=rows[0]["id"])
        self.assertTrue(details["product"]["description"].endswith("..."))
        await self.call("add_to_shortlist", user="Add seven distinct products",
                        items=[{"query": row["code"], "quantity": 2} for row in rows])
        first = await self.call("get_shortlist")
        second = await self.call("get_shortlist", page=2)
        self.assertEqual((len(first["items"]), len(second["items"])), (5, 2))
        self.assertEqual(first["total"], second["total"])
        self.assertEqual(first["line_count"], 7)


class ShortlistReducerTest(unittest.TestCase):
    def test_merge_reset_and_replacement_leave_inputs_intact(self):
        bolt = {
            "product_id": "P-0001", "quantity": 3, "unit_price": "1.85",
            "name": "Hex Bolt", "code": "FST-HB-M12X50", "currency": "MYR",
        }
        before = [bolt]
        addition = [{**bolt, "quantity": 2}]
        self.assertEqual(add_shortlist_items(before, addition)[0]["quantity"], 5)
        self.assertEqual(add_shortlist_items(before, {"replace": addition}), addition)
        self.assertEqual(add_shortlist_items(None, addition), addition)
        self.assertEqual(add_shortlist_items(before, {"replace": []}), [])
        self.assertEqual((bolt["quantity"], addition[0]["quantity"]), (3, 2))


if __name__ == "__main__":
    unittest.main()
