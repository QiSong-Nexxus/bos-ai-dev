"""Compatibility exports for the shared placeholder UI Draft API."""

from bos_agent.ui_draft_api import (
    PlaceholderUIDraftAPI,
    UIDraftNotFoundError,
    UIDraftVersionConflictError,
)


PlaceholderServiceRequestUIDraftAPI = PlaceholderUIDraftAPI

__all__ = [
    "PlaceholderServiceRequestUIDraftAPI",
    "UIDraftNotFoundError",
    "UIDraftVersionConflictError",
]
