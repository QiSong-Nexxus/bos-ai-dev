"""Minimal terminal entrypoint for the BuildingOS LangGraph agent."""

from __future__ import annotations

import base64
import json
import mimetypes
import uuid
from pathlib import Path
from typing import Any

from langchain.messages import AIMessage, HumanMessage

from bos_agent.backend import PlaceholderBackend
from bos_agent.graph import build_agent_graph
from bos_agent.runtime import create_demo_context
from bos_agent.scope import ScopeClassificationError
from bos_agent.settings import Settings


MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
SUPPORTED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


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


def _attachment_block(path: Path) -> dict[str, Any]:
    """Encode one local image or PDF as an OpenRouter content block."""

    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise ValueError(f"Attachment does not exist: {path}")
    if resolved.stat().st_size > MAX_ATTACHMENT_BYTES:
        raise ValueError("Attachments must be 20 MB or smaller in this local POC.")

    mime_type = mimetypes.guess_type(resolved.name)[0]
    if mime_type not in {*SUPPORTED_IMAGE_TYPES, "application/pdf"}:
        raise ValueError("Supported attachments are PDF, JPEG, PNG, WebP, and GIF.")

    encoded = base64.b64encode(resolved.read_bytes()).decode("ascii")
    data_url = f"data:{mime_type};base64,{encoded}"
    if mime_type == "application/pdf":
        return {
            "type": "file",
            "file": {"filename": resolved.name, "file_data": data_url},
        }
    return {"type": "image_url", "image_url": {"url": data_url}}


def _user_message(query: str, attachments: list[dict[str, Any]]) -> HumanMessage:
    if not attachments:
        return HumanMessage(content=query)
    return HumanMessage(content=[{"type": "text", "text": query}, *attachments])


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
    print(f"Model: {settings.main_model}")
    if settings.main_fallback_models:
        print(f"Fallbacks: {', '.join(settings.main_fallback_models)}")
    print(f"Scope model: {settings.scope_model}")
    if settings.scope_fallback_models:
        print(f"Scope fallbacks: {', '.join(settings.scope_fallback_models)}")
    print("Use '/attach PATH' to queue an image or PDF for your next request.")
    print("Use '/clear' to discard queued attachments, or 'exit' to quit.")

    attachments: list[dict[str, Any]] = []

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
        if query.casefold() == "/clear":
            attachments.clear()
            print("Queued attachments cleared.")
            continue
        if query.startswith("/attach "):
            raw_path = query.removeprefix("/attach ").strip()
            try:
                attachments.append(_attachment_block(Path(raw_path)))
            except (OSError, ValueError) as error:
                print(f"Attachment error: {error}")
            else:
                print(f"Queued attachment: {raw_path}")
            continue

        try:
            print("\nClassifying request…", flush=True)
            result = graph.invoke(
                {"messages": [_user_message(query, attachments)]},
                config=config,
                context=context,
            )
        except ScopeClassificationError as error:
            print(f"\nAgent unavailable: {error}")
            continue
        except Exception as error:
            print(f"\nAgent error: {error}")
            continue
        attachments.clear()

        response = _latest_ai_message(result.get("messages", []))
        if response is not None:
            print(f"\nAgent: {_message_text(response)}")
        _display_ui_events(result.get("ui_events", []))


if __name__ == "__main__":
    main()
