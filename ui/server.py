"""Local web interface for the BuildingOS LangGraph agent.

Run from the repository root with ``python ui/server.py``. The server deliberately
binds to localhost and keeps the OpenRouter key on the Python side.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import mimetypes
import re
import sys
import threading
import uuid
from dataclasses import replace
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
AGENT_SOURCE = REPOSITORY_ROOT / "sr-chat-poc" / "src"
STATIC_ROOT = Path(__file__).resolve().parent / "static"
sys.path.insert(0, str(AGENT_SOURCE))

from langchain.messages import AIMessage, HumanMessage  # noqa: E402

from bos_agent.domains import create_placeholder_backend  # noqa: E402
from bos_agent.graph import build_agent_graph  # noqa: E402
from bos_agent.runtime import create_demo_context  # noqa: E402
from bos_agent.settings import Settings  # noqa: E402
from bos_agent.ui_draft_api import UIDraftNotFoundError  # noqa: E402


MAX_REQUEST_BYTES = 28 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
SUPPORTED_MIME_TYPES = {
    "application/pdf",
    "image/gif",
    "image/jpeg",
    "image/png",
    "image/webp",
}
DRAFT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")


class APIError(ValueError):
    """An expected HTTP API failure with a safe client-facing message."""

    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


def validate_draft_id(value: Any) -> str:
    draft_id = str(value or "")
    if not DRAFT_ID_PATTERN.fullmatch(draft_id):
        raise APIError(HTTPStatus.BAD_REQUEST, "The draft ID is invalid.")
    return draft_id


def draft_id_from_path(path: str) -> str | None:
    prefix = "/api/drafts/"
    parsed_path = urlparse(path).path
    if not parsed_path.startswith(prefix):
        return None
    return validate_draft_id(unquote(parsed_path.removeprefix(prefix)))


def message_text(message: AIMessage) -> str:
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


def latest_ai_message(messages: list[Any]) -> AIMessage | None:
    for message in reversed(messages):
        if isinstance(message, AIMessage) and not message.tool_calls:
            return message
    return None


def decode_attachment(
    attachment: dict[str, Any],
) -> tuple[str, str, bytes, dict[str, Any]]:
    name = str(attachment.get("name") or "attachment").strip()
    mime_type = str(attachment.get("type") or "").lower()
    encoded = str(attachment.get("data") or "")
    if mime_type not in SUPPORTED_MIME_TYPES:
        raise ValueError(f"{name}: supported files are PDF, JPEG, PNG, WebP, and GIF.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError(f"{name}: the attachment data is invalid.") from error
    if len(raw) > MAX_ATTACHMENT_BYTES:
        raise ValueError(f"{name}: attachments must be 20 MB or smaller.")

    data_url = f"data:{mime_type};base64,{encoded}"
    if mime_type == "application/pdf":
        block = {"type": "file", "file": {"filename": name, "file_data": data_url}}
    else:
        block = {"type": "image_url", "image_url": {"url": data_url}}
    return name, mime_type, raw, block


def attachment_block(attachment: dict[str, Any]) -> dict[str, Any]:
    """Compatibility helper used by tests and callers that only need model content."""

    return decode_attachment(attachment)[3]


def user_message(query: str, attachments: list[dict[str, Any]]) -> HumanMessage:
    if not attachments:
        return HumanMessage(content=query)
    return HumanMessage(content=[{"type": "text", "text": query}, *attachments])


class AgentApplication:
    def __init__(self, settings: Settings) -> None:
        settings.require_api_key()
        self.settings = settings
        self.backend = create_placeholder_backend(settings)
        self.graph = build_agent_graph(settings)
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def conversation_lock(self, conversation_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(conversation_id, threading.Lock())

    def chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        query = str(payload.get("message") or "").strip()
        raw_attachments = payload.get("attachments") or []
        if not query and not raw_attachments:
            raise ValueError("Write a message or add an attachment first.")
        if not isinstance(raw_attachments, list) or len(raw_attachments) > 6:
            raise ValueError("A message can include up to 6 attachments.")

        requested_id = str(payload.get("conversation_id") or "")
        if requested_id and not requested_id.startswith("conversation_"):
            raise ValueError("The conversation ID is invalid.")
        conversation_id = requested_id or f"conversation_{uuid.uuid4().hex[:12]}"
        context = create_demo_context(self.backend, conversation_id=conversation_id)
        decoded = [decode_attachment(item) for item in raw_attachments]
        descriptors = tuple(
            self.backend.service("invoice").attachments.put(
                context,
                file_name=name,
                mime_type=mime_type,
                data=data,
            )
            for name, mime_type, data, _ in decoded
        )
        blocks = [block for _, _, _, block in decoded]

        visible_objects = payload.get("visible_objects") or []
        if not isinstance(visible_objects, list):
            raise ValueError("visible_objects must be an array.")
        safe_visible = tuple(
            {
                "object_id": validate_draft_id(item.get("object_id")),
                "object_type": str(item.get("object_type") or ""),
                "lifecycle": str(item.get("lifecycle") or ""),
                "version": int(item.get("version") or 0),
            }
            for item in visible_objects
            if isinstance(item, dict)
        )
        selected_object_id = payload.get("selected_object_id")
        if selected_object_id is not None:
            selected_object_id = validate_draft_id(selected_object_id)
            if selected_object_id not in {
                item["object_id"] for item in safe_visible
            }:
                raise ValueError("The selected draft must be included in visible_objects.")
        context = replace(
            context,
            attachments=descriptors,
            visible_objects=safe_visible,
            selected_object_id=selected_object_id,
        )

        config = {
            "configurable": {"thread_id": conversation_id},
            "recursion_limit": 30,
        }
        with self.conversation_lock(conversation_id):
            result = self.graph.invoke(
                {"messages": [user_message(query, blocks)]},
                config=config,
                context=context,
            )

        response = latest_ai_message(result.get("messages", []))
        return {
            "conversation_id": conversation_id,
            "message": message_text(response) if response else "",
            "ui_events": result.get("ui_events", []),
            "debug": {
                "active_task": result.get("active_task"),
                "active_task_revision": result.get("active_task_revision", 0),
            },
        }

    def get_draft(self, draft_id: str) -> dict[str, Any]:
        """Return one authoritative UI draft regardless of registered domain."""

        draft_id = validate_draft_id(draft_id)
        context = create_demo_context(self.backend, conversation_id="ui_draft_api")
        try:
            draft = self.backend.ui_drafts.get_draft(context.workspace_id, draft_id)
        except UIDraftNotFoundError as error:
            raise APIError(
                HTTPStatus.NOT_FOUND,
                "The selected draft could not be accessed.",
            ) from error
        return {"draft": draft}

    def put_draft(self, draft_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Reserved placeholder for a future UI-owned draft integration."""

        validate_draft_id(draft_id)
        raise APIError(
            HTTPStatus.NOT_IMPLEMENTED,
            "UI-originated draft updates are not enabled in this POC.",
        )


class RequestHandler(SimpleHTTPRequestHandler):
    server_version = "BuildingOSUI/1.0"

    def __init__(self, *args: Any, application: AgentApplication, **kwargs: Any) -> None:
        self.application = application
        super().__init__(*args, directory=str(STATIC_ROOT), **kwargs)

    def log_message(self, format: str, *args: Any) -> None:
        sys.stdout.write(f"[ui] {self.address_string()} — {format % args}\n")

    def end_headers(self) -> None:
        """Disable caching so local UI code and markup cannot become mismatched."""

        if not any(
            header.lower().startswith(b"cache-control:")
            for header in getattr(self, "_headers_buffer", [])
        ):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_json(self, status: HTTPStatus, value: dict[str, Any]) -> None:
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/config":
            self.send_json(
                HTTPStatus.OK,
                {
                    "model": self.application.settings.main_model,
                    "max_attachment_bytes": MAX_ATTACHMENT_BYTES,
                },
            )
            return
        if self.path == "/health":
            self.send_json(HTTPStatus.OK, {"ok": True})
            return
        try:
            draft_id = draft_id_from_path(self.path)
            if draft_id is not None:
                self.send_json(HTTPStatus.OK, self.application.get_draft(draft_id))
                return
        except APIError as error:
            self.send_json(error.status, {"error": str(error)})
            return
        # This is a local development UI. Always send the current asset instead of
        # allowing a cached HTML/JS pair from different revisions to produce a
        # partially initialized interface.
        if "If-Modified-Since" in self.headers:
            del self.headers["If-Modified-Since"]
        if "If-None-Match" in self.headers:
            del self.headers["If-None-Match"]
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/api/chat":
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length <= 0 or content_length > MAX_REQUEST_BYTES:
                raise ValueError("The request is empty or too large.")
            payload = json.loads(self.rfile.read(content_length))
            if not isinstance(payload, dict):
                raise ValueError("The request body must be an object.")
            response = self.application.chat(payload)
        except APIError as error:
            self.send_json(error.status, {"error": str(error)})
            return
        except (json.JSONDecodeError, ValueError) as error:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            return
        except Exception as error:
            print(f"[ui] Agent error: {error!r}", file=sys.stderr)
            self.send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "The agent could not complete this request. Check the server output."},
            )
            return
        self.send_json(HTTPStatus.OK, response)

    def do_PUT(self) -> None:  # noqa: N802
        try:
            draft_id = draft_id_from_path(self.path)
            if draft_id is None:
                self.send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
                return
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length <= 0 or content_length > MAX_REQUEST_BYTES:
                raise APIError(
                    HTTPStatus.BAD_REQUEST,
                    "The request is empty or too large.",
                )
            payload = json.loads(self.rfile.read(content_length))
            if not isinstance(payload, dict):
                raise APIError(
                    HTTPStatus.BAD_REQUEST,
                    "The request body must be an object.",
                )
            response = self.application.put_draft(draft_id, payload)
        except json.JSONDecodeError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON."})
            return
        except APIError as error:
            self.send_json(error.status, {"error": str(error)})
            return
        except Exception as error:
            print(f"[ui] Draft API error: {error!r}", file=sys.stderr)
            self.send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "The draft could not be updated."},
            )
            return
        self.send_json(HTTPStatus.OK, response)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local BuildingOS chat UI.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    arguments = parser.parse_args()

    settings = Settings.from_env()
    try:
        application = AgentApplication(settings)
    except RuntimeError as error:
        raise SystemExit(str(error)) from error

    handler = lambda *args, **kwargs: RequestHandler(  # noqa: E731
        *args, application=application, **kwargs
    )
    server = ThreadingHTTPServer((arguments.host, arguments.port), handler)
    print(f"BuildingOS Agent UI: http://{arguments.host}:{arguments.port}")
    print(f"Model: {settings.main_model}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping UI.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
