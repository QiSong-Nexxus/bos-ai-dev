"""Typed state, runtime context, and tool inputs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from langchain.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import TypedDict


RequestType = Literal["business_assistant", "command_request"]
TaskStatus = Literal[
    "collecting",
    "awaiting_user_input",
    "ready_for_review",
    "completed",
    "cancelled",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentAttachment(StrictModel):
    """Immutable metadata for one trusted current-turn upload."""

    attachment_id: str
    file_name: str
    mime_type: str
    size_bytes: int
    sha256: str


class TaskIntent(StrictModel):
    request_type: RequestType
    domain: str
    operation: str


class TaskTarget(StrictModel):
    object_type: str
    object_id: str
    object_version: int | None = None


class TaskArtifact(StrictModel):
    kind: Literal["text", "draft"] | None = None
    content: str | None = None
    domain: str | None = None
    draft_id: str | None = None
    draft_version: int | None = None
    patch: dict[str, Any] | None = None
    validation_receipt: str | None = None


class ActiveTask(StrictModel):
    schema_version: int = 1
    task_id: str
    status: TaskStatus
    intent: TaskIntent
    original_request: str
    collected_fields: dict[str, Any] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    last_question: str = ""
    target: TaskTarget | None = None
    resolved_refs: dict[str, str | None] = Field(default_factory=dict)
    artifact: TaskArtifact = Field(default_factory=TaskArtifact)


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    active_task: dict[str, Any] | None
    active_task_revision: int
    ui_events: list[dict[str, Any]]


@dataclass(frozen=True)
class AgentRuntimeContext:
    """Immutable, trusted dependencies and authorization context for one run."""

    actor_id: str
    actor_name: str
    workspace_id: str
    conversation_id: str
    timezone: str
    permitted_building_ids: frozenset[str]
    capabilities: frozenset[str]
    backend: Any = field(repr=False, compare=False)
    attachments: tuple[AgentAttachment, ...] = ()
    visible_objects: tuple[dict[str, Any], ...] = ()
    selected_object_id: str | None = None

    def has_capability(self, capability: str) -> bool:
        return capability in self.capabilities

    def prompt_view(self) -> dict[str, Any]:
        visible_objects = [
            {
                "object_id": value.get("object_id") or value.get("_id"),
                "object_type": value.get("object_type"),
                "lifecycle": value.get("lifecycle"),
                "version": value.get("version"),
            }
            for value in self.visible_objects
            if isinstance(value, dict)
        ]
        return {
            "actor": {
                "display_name": self.actor_name,
                "timezone": self.timezone,
            },
            "workspace_id": self.workspace_id,
            "capabilities": sorted(self.capabilities),
            "attachments": [
                attachment.model_dump(mode="json")
                for attachment in self.attachments
            ],
            "visible_objects": visible_objects,
            "selected_object_id": self.selected_object_id,
        }
