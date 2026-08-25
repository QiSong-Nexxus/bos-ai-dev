"""Placeholder API representing authoritative Service Request drafts in the UI."""

from __future__ import annotations

import copy
import threading
from typing import Any


class UIDraftNotFoundError(LookupError):
    pass


class UIDraftVersionConflictError(RuntimeError):
    pass


class PlaceholderServiceRequestUIDraftAPI:
    """Thread-safe stand-in for UI GET and POST draft endpoints."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._drafts: dict[tuple[str, str], dict[str, Any]] = {}

    def get_draft(self, workspace_id: str, draft_id: str) -> dict[str, Any]:
        """GET the current authoritative UI draft."""

        with self._lock:
            draft = self._drafts.get((workspace_id, draft_id))
            if draft is None:
                raise UIDraftNotFoundError(draft_id)
            return copy.deepcopy(draft)

    def post_draft(
        self,
        workspace_id: str,
        draft: dict[str, Any],
        *,
        expected_version: int | None,
    ) -> dict[str, Any]:
        """POST a complete UI draft with optimistic version checking."""

        draft_id = str(draft.get("object_id") or "")
        if not draft_id:
            raise ValueError("A UI draft requires an object_id.")
        with self._lock:
            key = (workspace_id, draft_id)
            current = self._drafts.get(key)
            if expected_version is None:
                if current is not None:
                    raise UIDraftVersionConflictError(draft_id)
            elif current is None or int(current.get("version", 0)) != expected_version:
                raise UIDraftVersionConflictError(draft_id)
            self._drafts[key] = copy.deepcopy(draft)
            return copy.deepcopy(draft)

    def seed_draft(self, workspace_id: str, draft: dict[str, Any]) -> None:
        """Test/demo helper that simulates a draft already open in the UI."""

        draft_id = str(draft.get("object_id") or "")
        if not draft_id:
            raise ValueError("A UI draft requires an object_id.")
        with self._lock:
            self._drafts[(workspace_id, draft_id)] = copy.deepcopy(draft)
