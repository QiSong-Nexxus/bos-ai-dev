"""Minimal terminal entrypoint for the BuildingOS LangGraph agent."""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

from langchain.messages import AIMessage, HumanMessage

from bos_agent.domains import create_placeholder_backend
from bos_agent.graph import build_agent_graph
from bos_agent.runtime import create_demo_context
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


def _display_ui_events(events: list[dict[str, Any]]) -> str | None:
    latest_draft_id = None
    for event in events:
        event_type = event.get("type", "ui_event")
        print(f"\n[{event_type}]")
        print(json.dumps(event, indent=2, ensure_ascii=False))
        if event_type == "upsert_draft" and event.get("draft", {}).get("object_id"):
            latest_draft_id = str(event["draft"]["object_id"])
    return latest_draft_id


def _attachment_payload(path: Path) -> dict[str, Any]:
    """Read one local upload and prepare trusted bytes plus model content."""

    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise ValueError(f"Attachment does not exist: {path}")
    if resolved.stat().st_size > MAX_ATTACHMENT_BYTES:
        raise ValueError("Attachments must be 20 MB or smaller in this local POC.")

    mime_type = mimetypes.guess_type(resolved.name)[0]
    if mime_type not in {*SUPPORTED_IMAGE_TYPES, "application/pdf"}:
        raise ValueError("Supported attachments are PDF, JPEG, PNG, WebP, and GIF.")

    data = resolved.read_bytes()
    encoded = base64.b64encode(data).decode("ascii")
    data_url = f"data:{mime_type};base64,{encoded}"
    if mime_type == "application/pdf":
        block = {
            "type": "file",
            "file": {"filename": resolved.name, "file_data": data_url},
        }
    else:
        block = {"type": "image_url", "image_url": {"url": data_url}}
    return {
        "file_name": resolved.name,
        "mime_type": mime_type,
        "data": data,
        "block": block,
    }


def _user_message(query: str, attachments: list[dict[str, Any]]) -> HumanMessage:
    if not attachments:
        return HumanMessage(content=query)
    return HumanMessage(content=[{"type": "text", "text": query}, *attachments])


def _invoke_turn(
    *,
    graph: Any,
    backend: Any,
    context: Any,
    config: dict[str, Any],
    query: str,
    attachments: list[dict[str, Any]],
) -> dict[str, Any]:
    """Invoke one turn with trusted upload metadata and model content blocks."""

    descriptors = tuple(
        backend.service("invoice").attachments.put(
            context,
            file_name=attachment["file_name"],
            mime_type=attachment["mime_type"],
            data=attachment["data"],
        )
        for attachment in attachments
    )
    turn_context = replace(context, attachments=descriptors)
    return graph.invoke(
        {
            "messages": [
                _user_message(
                    query,
                    [attachment["block"] for attachment in attachments],
                )
            ]
        },
        config=config,
        context=turn_context,
    )


def _print_result(result: dict[str, Any]) -> str | None:
    response = _latest_ai_message(result.get("messages", []))
    if response is not None:
        print(f"\nAgent: {_message_text(response)}")
    return _display_ui_events(result.get("ui_events", []))


def _load_attachments(paths: list[str]) -> list[dict[str, Any]]:
    attachments = []
    for raw_path in paths:
        attachments.append(_attachment_payload(Path(raw_path)))
        print(f"Queued attachment: {raw_path}")
    return attachments


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the BuildingOS Service Request and Invoice draft agent."
    )
    parser.add_argument(
        "--attach",
        action="append",
        default=[],
        metavar="PATH",
        help="Queue an image or PDF before the first prompt; may be repeated.",
    )
    parser.add_argument(
        "--query",
        help="Run one prompt non-interactively and exit.",
    )
    arguments = parser.parse_args()

    settings = Settings.from_env()
    try:
        settings.require_api_key()
    except RuntimeError as error:
        raise SystemExit(str(error)) from error

    backend = create_placeholder_backend(settings)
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
    print(f"Invoice extraction model: {settings.resolved_invoice_model}")
    if settings.resolved_invoice_fallback_models:
        print(
            "Invoice extraction fallbacks: "
            f"{', '.join(settings.resolved_invoice_fallback_models)}"
        )
    print("Use '/attach PATH' to queue an image or PDF for your next request.")
    print("Use '/attachments' to list the queue and '/draft' to inspect the latest draft.")
    print("Use '/clear' to discard queued attachments, '/help' for help, or 'exit' to quit.")

    try:
        attachments = _load_attachments(arguments.attach)
    except (OSError, ValueError) as error:
        raise SystemExit(f"Attachment error: {error}") from error
    latest_draft_id: str | None = None

    if arguments.query is not None:
        if not arguments.query.strip() and not attachments:
            raise SystemExit("--query must contain text when no attachment is queued.")
        try:
            print("\nPreparing response…", flush=True)
            result = _invoke_turn(
                graph=graph,
                backend=backend,
                context=context,
                config=config,
                query=arguments.query.strip(),
                attachments=attachments,
            )
        except Exception as error:
            raise SystemExit(f"Agent error: {error}") from error
        _print_result(result)
        return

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
        if query.casefold() == "/attachments":
            if not attachments:
                print("No attachments are queued.")
            else:
                for index, attachment in enumerate(attachments, start=1):
                    size_kb = len(attachment["data"]) / 1024
                    print(
                        f"{index}. {attachment['file_name']} "
                        f"({attachment['mime_type']}, {size_kb:.1f} KB)"
                    )
            continue
        if query.casefold() == "/draft":
            if latest_draft_id is None:
                print("No agent-generated draft is available yet.")
                continue
            try:
                draft = backend.ui_drafts.get_draft(
                    context.workspace_id,
                    latest_draft_id,
                )
            except LookupError:
                print("The latest draft is no longer available.")
            else:
                print(json.dumps(draft, indent=2, ensure_ascii=False))
            continue
        if query.casefold() == "/help":
            print("/attach PATH   Queue one image or PDF for the next prompt")
            print("/attachments   List queued attachments")
            print("/clear         Clear queued attachments")
            print("/draft         Print the latest authoritative draft JSON")
            print("exit            Quit")
            continue
        if query.startswith("/attach "):
            raw_path = query.removeprefix("/attach ").strip()
            try:
                attachments.append(_attachment_payload(Path(raw_path)))
            except (OSError, ValueError) as error:
                print(f"Attachment error: {error}")
            else:
                print(f"Queued attachment: {raw_path}")
            continue

        try:
            print("\nPreparing response…", flush=True)
            result = _invoke_turn(
                graph=graph,
                backend=backend,
                context=context,
                config=config,
                query=query,
                attachments=attachments,
            )
        except Exception as error:
            print(f"\nAgent error: {error}")
            continue
        attachments.clear()

        latest_draft_id = _print_result(result) or latest_draft_id


if __name__ == "__main__":
    main()
