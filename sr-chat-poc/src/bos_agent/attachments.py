"""Trusted, process-local attachment storage for the local agent POC."""

from __future__ import annotations

import hashlib
import threading
import time
import uuid
from dataclasses import dataclass

from bos_agent.schemas import AgentAttachment, AgentRuntimeContext


class AttachmentNotFoundError(LookupError):
    pass


@dataclass(frozen=True)
class StoredAttachment:
    descriptor: AgentAttachment
    actor_id: str
    workspace_id: str
    conversation_id: str
    created_monotonic: float
    data: bytes


class AttachmentStore:
    """Keeps upload bytes outside prompts, graph state, and tool arguments."""

    def __init__(self, *, ttl_seconds: int = 60 * 60) -> None:
        self._lock = threading.RLock()
        self._attachments: dict[str, StoredAttachment] = {}
        self._ttl_seconds = ttl_seconds

    def put(
        self,
        context: AgentRuntimeContext,
        *,
        file_name: str,
        mime_type: str,
        data: bytes,
    ) -> AgentAttachment:
        descriptor = AgentAttachment(
            attachment_id=f"att_{uuid.uuid4().hex}",
            file_name=file_name,
            mime_type=mime_type,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )
        stored = StoredAttachment(
            descriptor=descriptor,
            actor_id=context.actor_id,
            workspace_id=context.workspace_id,
            conversation_id=context.conversation_id,
            created_monotonic=time.monotonic(),
            data=bytes(data),
        )
        with self._lock:
            self._attachments[descriptor.attachment_id] = stored
        return descriptor

    def get(
        self,
        context: AgentRuntimeContext,
        attachment_id: str,
    ) -> StoredAttachment:
        visible_ids = {item.attachment_id for item in context.attachments}
        if attachment_id not in visible_ids:
            raise AttachmentNotFoundError(attachment_id)
        with self._lock:
            stored = self._attachments.get(attachment_id)
        if (
            stored is None
            or stored.actor_id != context.actor_id
            or stored.workspace_id != context.workspace_id
            or stored.conversation_id != context.conversation_id
            or time.monotonic() - stored.created_monotonic > self._ttl_seconds
        ):
            raise AttachmentNotFoundError(attachment_id)
        return stored
