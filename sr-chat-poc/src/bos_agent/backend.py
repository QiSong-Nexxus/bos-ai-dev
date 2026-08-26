"""Domain-agnostic backend service container and response helpers."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any


def success(data: dict[str, Any], message: str) -> dict[str, Any]:
    """Build the common successful tool-response envelope."""

    return {
        "ok": True,
        "data": data,
        "error": None,
        "meta": {"request_id": f"req_{uuid.uuid4().hex[:12]}", "tool_version": "2"},
        "message": message,
    }


def failure(
    code: str,
    message: str,
    *,
    retryable: bool = False,
    suggested_action: str = "stop",
    missing_fields: list[str] | None = None,
    candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the common failed tool-response envelope."""

    return {
        "ok": False,
        "data": None,
        "error": {
            "code": code,
            "message": message,
            "retryable": retryable,
            "suggested_action": suggested_action,
            "missing_fields": missing_fields or [],
            "candidates": candidates or [],
        },
        "meta": {"request_id": f"req_{uuid.uuid4().hex[:12]}", "tool_version": "2"},
    }


class Backend:
    """Immutable registry of domain service adapters."""

    def __init__(self, services: Mapping[str, Any], *, ui_drafts: Any = None) -> None:
        if not services:
            raise ValueError("At least one domain service must be registered.")
        self._services = MappingProxyType(dict(services))
        self._ui_drafts = ui_drafts

    def service(self, domain_key: str) -> Any:
        """Return the adapter registered for ``domain_key``."""

        try:
            return self._services[domain_key]
        except KeyError as error:
            raise LookupError(
                f"No backend service is registered for domain '{domain_key}'."
            ) from error

    @property
    def ui_drafts(self) -> Any:
        """Return the shared UI draft repository used by local application routes."""

        if self._ui_drafts is None:
            raise LookupError("No UI draft repository is registered.")
        return self._ui_drafts
