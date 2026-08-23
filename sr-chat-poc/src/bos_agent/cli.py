"""Minimal terminal entrypoint for the BuildingOS LangGraph agent."""

from __future__ import annotations

import json
import uuid
from typing import Any

from langchain.messages import AIMessage, HumanMessage

from bos_agent.backend import PlaceholderBackend
from bos_agent.graph import build_agent_graph
from bos_agent.runtime import create_demo_context
from bos_agent.settings import Settings


def _message_text(message: AIMessage) -> str:
    text = getattr(message, "text", None)
    if isinstance(text, str):
        return text
    if isinstance(message.content, str):
        return message.content
    if isinstance(message.content, list):
        return "".join(
            str(block.get("text", ""))
            for block in message.content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    return str(message.content)


def _latest_ai_message(messages: list[Any]) -> AIMessage | None:
    for message in reversed(messages):
        if isinstance(message, AIMessage) and not message.tool_calls:
            return message
    return None


def _display_ui_events(events: list[dict[str, Any]]) -> None:
    for event in events:
        event_type = event.get("type", "ui_event")
        print(f"\n[{event_type}]")
        print(json.dumps(event, indent=2, ensure_ascii=False))


def main() -> None:
    settings = Settings.from_env()
    try:
        settings.require_api_key()
    except RuntimeError as error:
        raise SystemExit(str(error)) from error

    backend = PlaceholderBackend()
    conversation_id = f"conversation_{uuid.uuid4().hex[:12]}"
    context = create_demo_context(
        backend,
        conversation_id=conversation_id,
    )
    graph = build_agent_graph(settings)
    config = {
        "configurable": {"thread_id": conversation_id},
        "recursion_limit": 30,
    }

    print("BuildingOS Agent")
    print(f"Model: {settings.gemini_model}")
    print(f"Scope model: {settings.scope_model}")
    print("Type a request, or type 'exit' to quit.")

    while True:
        try:
            query = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not query:
            continue
        if query.casefold() in {"exit", "quit"}:
            break

        try:
            result = graph.invoke(
                {"messages": [HumanMessage(content=query)]},
                config=config,
                context=context,
            )
        except Exception as error:
            print(f"\nAgent error: {error}")
            continue

        response = _latest_ai_message(result.get("messages", []))
        if response is not None:
            print(f"\nAgent: {_message_text(response)}")
        _display_ui_events(result.get("ui_events", []))


if __name__ == "__main__":
    main()
