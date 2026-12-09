"""Exercise the actual graph and catalog tools with deterministic model replies."""

import asyncio
import json

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage

from sudu_catalog.agent import build_agent
from sudu_catalog.cli import run_session


class ScriptedChatModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        assert {tool.name for tool in tools} == {
            "search_products",
            "get_product_details",
            "add_to_shortlist",
            "get_shortlist",
        }
        return self


def tool_call(name, args, call_id):
    return {"name": name, "args": args, "id": call_id}


def test_clarification_uses_same_checkpoint():
    model = ScriptedChatModel(messages=iter([
        AIMessage("", tool_calls=[
            tool_call("search_products", {"query": "Cable Gland PG16"}, "search"),
        ]),
        AIMessage("Do you want nylon or brass?"),
        AIMessage("", tool_calls=[
            tool_call("get_product_details", {"product_id": "P-0018"}, "details"),
        ]),
        AIMessage("The brass option is P-0018."),
    ]))

    async def run():
        graph = build_agent(model)
        config = {"configurable": {"thread_id": "clerk"}}
        before = await graph.ainvoke({"messages": [("user", "Cable Gland PG16")]}, config)
        assert before["selected_product"] is None
        assert {"P-0017", "P-0018"} <= {
            option["id"] for option in before["pending_choices"]["options"]
        }
        after = await graph.ainvoke({"messages": [("user", "Brass, please.")]}, config)
        assert after["selected_product"]["id"] == "P-0018"
        assert after["pending_choices"] is None
        payloads = [
            json.loads(message.content)
            for message in after["messages"] if isinstance(message, ToolMessage)
        ]
        assert [payload["status"] for payload in payloads] == ["needs_clarification", "details"]
        assert payloads[-1]["product"]["id"] == "P-0018"

    asyncio.run(run())


def test_parallel_additions_do_not_execute():
    model = ScriptedChatModel(messages=iter([
        AIMessage("", tool_calls=[
            tool_call("add_to_shortlist", {"items": [{"query": "FST-HB-M12X50", "quantity": 3}]}, "first"),
            tool_call("add_to_shortlist", {"items": [{"query": "FST-HB-M12X50", "quantity": 2}]}, "second"),
        ]),
        AIMessage("I need to submit the additions together."),
    ]))

    async def run():
        graph = build_agent(model)
        state = await graph.ainvoke(
            {"messages": [("user", "Add three and two FST-HB-M12X50 bolts.")]},
            {"configurable": {"thread_id": "parallel"}},
        )
        assert not state.get("shortlist")
        results = [message for message in state["messages"] if isinstance(message, ToolMessage)]
        assert len(results) == 2
        assert all(message.status == "error" for message in results)

    asyncio.run(run())


def test_terminal_displays_reply_and_tool_trace(monkeypatch, capsys, caplog):
    model = ScriptedChatModel(messages=iter([
        AIMessage("", tool_calls=[tool_call("get_shortlist", {}, "shortlist")]),
        AIMessage("Your shortlist is empty."),
    ]))
    user_inputs = iter(["Show my shortlist.", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(user_inputs))
    caplog.set_level("INFO", logger="sudu_catalog")

    asyncio.run(run_session(model, trace=True))

    assert "Assistant> Your shortlist is empty." in capsys.readouterr().out
    assert "Catalog tool get_shortlist (success)" in caplog.text
    assert "Model call" in caplog.text
    assert "usage" not in caplog.text
