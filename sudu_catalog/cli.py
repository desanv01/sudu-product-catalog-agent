"""Run a catalog conversation in a single terminal session."""

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path
from uuid import uuid4

import anthropic
import openai
from dotenv import load_dotenv
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from pydantic import SecretStr


class ProviderConfigurationError(ValueError):
    """Human-readable configuration error with no credential values."""


class _BearerChatAnthropic(ChatAnthropic):
    """Pass gateway bearer auth explicitly to the pinned Anthropic integration."""

    auth_token: SecretStr

    @property
    def _client_params(self):
        params = super()._client_params.copy()
        params["api_key"] = None
        params["auth_token"] = self.auth_token.get_secret_value()
        return params

    @property
    def lc_secrets(self) -> dict[str, str]:
        return {**super().lc_secrets, "auth_token": "ANTHROPIC_AUTH_TOKEN"}


def configured_model(provider: str, model_name: str | None = None) -> BaseChatModel:
    """Use credentials and endpoints for the selected provider only."""
    settings = {"timeout": 20, "max_retries": 0, "max_tokens": 800}
    if provider == "anthropic":
        base_url = os.getenv("ANTHROPIC_BASE_URL")
        auth_token = os.getenv("ANTHROPIC_AUTH_TOKEN")
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if auth_token and not base_url:
            raise ProviderConfigurationError("Set ANTHROPIC_BASE_URL for the configured bearer token.")
        if not api_key and not auth_token:
            raise ProviderConfigurationError("Set ANTHROPIC_API_KEY or configure an Anthropic gateway token.")
        if not model_name:
            raise ProviderConfigurationError("Set SUDU_MODEL or pass --model for the Anthropic backend.")
        if auth_token:
            return _BearerChatAnthropic(
                model=model_name,
                api_key="",
                auth_token=SecretStr(auth_token),
                base_url=base_url,
                **settings,
            )
        return ChatAnthropic(
            model=model_name,
            api_key=api_key,
            base_url=base_url or "https://api.anthropic.com",
            **settings,
        )

    from langchain_openai import ChatOpenAI

    if provider == "deepseek":
        api_key = os.getenv("DEEPSEEK_API_KEY")
        if not api_key:
            raise ProviderConfigurationError("Set DEEPSEEK_API_KEY to use the DeepSeek backend.")
        return ChatOpenAI(
            model=model_name or "deepseek-flash",
            api_key=api_key,
            base_url=os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com",
            extra_body={"thinking": {"type": "disabled"}},
            use_responses_api=False,
            temperature=0,
            **settings,
        )

    if provider == "openai":
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ProviderConfigurationError("Set OPENAI_API_KEY to use the OpenAI-compatible backend.")
        if not model_name:
            raise ProviderConfigurationError("Set SUDU_MODEL or pass --model for the OpenAI-compatible backend.")
        return ChatOpenAI(
            model=model_name,
            api_key=api_key,
            base_url=os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1",
            use_responses_api=False,
            **settings,
        )
    raise ProviderConfigurationError("Choose deepseek, openai, or anthropic as the provider.")


async def run_session(model: BaseChatModel, *, trace: bool = False) -> None:
    from sudu_catalog.agent import build_agent

    agent = build_agent(model)
    config = {"configurable": {"thread_id": uuid4().hex}, "recursion_limit": 20}
    print("Product catalog assistant. Type /exit to quit.")
    while True:
        try:
            user_text = (await asyncio.to_thread(input, "\nYou> ")).strip()
        except EOFError:
            break
        if user_text.casefold() in {"/exit", "/quit"}:
            break
        if not user_text:
            continue

        reply = ""
        async for update in agent.astream(
            {"messages": [("user", user_text)]}, config, stream_mode="updates"
        ):
            for state_update in update.values():
                for message in (state_update or {}).get("messages", []):
                    if trace and isinstance(message, ToolMessage):
                        logging.getLogger(__name__).info(
                            "Catalog tool %s (%s)", message.name, message.status
                        )
                    if isinstance(message, AIMessage) and not message.tool_calls:
                        reply = message.text
        print(f"Assistant> {reply or 'The model did not return a text reply.'}")


async def _run_configured_session(model: BaseChatModel, *, trace: bool) -> None:
    try:
        await run_session(model, trace=trace)
    finally:
        # Close the provider transport while the Windows event loop is still live.
        client = (
            vars(model).get("_async_client")
            if isinstance(model, ChatAnthropic)
            else getattr(model, "root_async_client", None)
        )
        if client is not None:
            await client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Chat with the product catalog.")
    parser.add_argument("--provider", choices=("deepseek", "openai", "anthropic"))
    parser.add_argument("--model", help="Tool-capable model ID for the selected provider")
    parser.add_argument("--trace", action="store_true", help="Show tool names and model timing")
    options = parser.parse_args()
    project_root = Path(__file__).resolve().parents[1]
    load_dotenv(project_root / ".env.local")
    load_dotenv(project_root / ".env")
    if options.trace:
        logging.getLogger("sudu_catalog").setLevel(logging.INFO)
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("[trace] %(message)s"))
        logging.getLogger("sudu_catalog").addHandler(handler)

    try:
        model = configured_model(
            options.provider or os.getenv("SUDU_PROVIDER") or "deepseek",
            options.model or os.getenv("SUDU_MODEL"),
        )
    except ProviderConfigurationError as error:
        print(f"Configuration error. {error}", file=sys.stderr)
        return 2
    except ValueError:
        print("Configuration error. Check the selected provider settings.", file=sys.stderr)
        return 2

    try:
        asyncio.run(_run_configured_session(model, trace=options.trace))
    except KeyboardInterrupt:
        print()
        return 130
    except (anthropic.APIStatusError, openai.APIStatusError) as error:
        print(f"Provider rejected the request (HTTP {error.status_code}).", file=sys.stderr)
        return 1
    except (anthropic.APIConnectionError, openai.APIConnectionError):
        print("Could not reach the configured provider.", file=sys.stderr)
        return 1
    except GraphRecursionError:
        print("The assistant reached the tool-call limit for this turn.", file=sys.stderr)
        return 1
    return 0
