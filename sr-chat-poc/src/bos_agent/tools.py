"""Shared tools and helpers used by every draft domain."""

import json
import uuid
from typing import Any, Literal

from langchain.messages import HumanMessage, ToolMessage
from langchain.tools import ToolRuntime, tool
from langgraph.types import Command

from bos_agent.schemas import (
    ActiveTask,
    AgentRuntimeContext,
    AgentState,
    RequestType,
    TaskArtifact,
    TaskStatus,
    TaskTarget,
)


Runtime = ToolRuntime[AgentRuntimeContext, AgentState]


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def tool_command(
    runtime: Runtime,
    result: dict[str, Any],
    **state_updates: Any,
) -> Command:
    """Return a tool result and optional graph-state updates atomically."""

    return Command(
        update={
            **state_updates,
            "messages": [
                ToolMessage(
                    content=json_text(result),
                    tool_call_id=runtime.tool_call_id,
                )
            ],
        }
    )


def tool_failure(
    code: str,
    message: str,
    *,
    suggested_action: str = "stop",
) -> dict[str, Any]:
    return {
        "ok": False,
        "data": None,
        "error": {
            "code": code,
            "message": message,
            "retryable": False,
            "suggested_action": suggested_action,
            "missing_fields": [],
            "candidates": [],
        },
        "meta": {"request_id": f"req_{uuid.uuid4().hex[:12]}", "tool_version": "1"},
    }


def latest_user_text(state: AgentState) -> str:
    for message in reversed(state.get("messages", [])):
        if isinstance(message, HumanMessage):
            return message.text
    return ""


@tool
def transition_active_task(
    action: Literal["start", "patch", "complete", "cancel"],
    expected_revision: int,
    runtime: Runtime,
    status: TaskStatus | None = None,
    request_type: RequestType | None = None,
    domain: str | None = None,
    operation: str | None = None,
    original_request: str | None = None,
    collected_fields: dict[str, Any] | None = None,
    resolved_refs: dict[str, str | None] | None = None,
    missing_fields: list[str] | None = None,
    last_question: str | None = None,
    target: TaskTarget | None = None,
    artifact: TaskArtifact | None = None,
) -> Command:
    """Update conversational task continuity without changing any product object.

    Use this for clarification, multi-turn drafting, completion, or cancellation.
    A new task never inherits fields from the previous task. The revision prevents
    two concurrent turns from silently overwriting each other.
    """

    current_revision = int(runtime.state.get("active_task_revision", 0))
    if expected_revision != current_revision:
        return tool_command(
            runtime,
            tool_failure(
                "STATE_VERSION_CONFLICT",
                "The active task changed. Re-read it before updating the task.",
                suggested_action="reload",
            ),
        )

    current_raw = runtime.state.get("active_task")
    if action == "start":
        if not request_type or not domain or not operation:
            return tool_command(
                runtime,
                tool_failure(
                    "INVALID_TASK_TRANSITION",
                    "Starting a task requires request_type, domain, and operation.",
                ),
            )
        task = ActiveTask(
            task_id=f"task_{uuid.uuid4().hex[:12]}",
            status=status or "collecting",
            intent={
                "request_type": request_type,
                "domain": domain,
                "operation": operation,
            },
            original_request=original_request or latest_user_text(runtime.state),
            collected_fields=collected_fields or {},
            missing_fields=missing_fields or [],
            last_question=last_question or "",
            target=target,
            resolved_refs=resolved_refs or {},
            artifact=artifact or TaskArtifact(),
        )
    else:
        if not current_raw:
            return tool_command(
                runtime,
                tool_failure(
                    "INVALID_TASK_TRANSITION",
                    "There is no active task to update.",
                ),
            )
        task = ActiveTask.model_validate(current_raw)
        if action == "cancel":
            task.status = "cancelled"
            task.last_question = ""
        elif action == "complete":
            task.status = "completed"
            task.last_question = ""
            task.missing_fields = []
        elif action == "patch":
            if status:
                task.status = status
            if collected_fields:
                task.collected_fields.update(collected_fields)
            if resolved_refs:
                task.resolved_refs.update(resolved_refs)
            if missing_fields is not None:
                task.missing_fields = missing_fields
            if last_question is not None:
                task.last_question = last_question
            if target is not None:
                task.target = target
            if artifact is not None:
                task.artifact = artifact

    new_revision = current_revision + 1
    result = {
        "ok": True,
        "data": {
            "task_id": task.task_id,
            "status": task.status,
            "revision": new_revision,
        },
        "error": None,
        "meta": {"request_id": f"req_{uuid.uuid4().hex[:12]}", "tool_version": "1"},
    }
    return tool_command(
        runtime,
        result,
        active_task=task.model_dump(mode="json"),
        active_task_revision=new_revision,
    )


CORE_TOOLS = [transition_active_task]
