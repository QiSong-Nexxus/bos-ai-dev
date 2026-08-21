"""Bounded LangChain tools used by the BuildingOS agent."""

import copy
import json
import re
import uuid
from typing import Any, Literal

from langchain.messages import HumanMessage, ToolMessage
from langchain.tools import ToolRuntime, tool
from langgraph.types import Command

from bos_agent.schemas import (
    ActiveTask,
    AgentRuntimeContext,
    AgentState,
    LocationKind,
    RequestType,
    ServiceRequestOperation,
    TaskArtifact,
    TaskIntent,
    TaskTarget,
    TaskStatus,
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _tool_command(
    runtime: ToolRuntime[AgentRuntimeContext, AgentState],
    result: dict[str, Any],
    **state_updates: Any,
) -> Command:
    return Command(
        update={
            **state_updates,
            "messages": [
                ToolMessage(
                    content=_json(result),
                    tool_call_id=runtime.tool_call_id,
                )
            ],
        }
    )


def _failure(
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


def _latest_user_text(state: AgentState) -> str:
    for message in reversed(state.get("messages", [])):
        if isinstance(message, HumanMessage):
            return message.text
    return ""


def _is_explicit_confirmation(state: AgentState) -> bool:
    """Conservatively recognize confirmation of the proposal shown last turn."""

    text = re.sub(r"[.!]+$", "", _latest_user_text(state).strip().casefold())
    return bool(
        re.fullmatch(
            r"(?:yes|confirmed?|looks good|go ahead|create it|save it|submit it|"
            r"yes[, ]+(?:create|save|submit) it|go ahead and (?:create|save|submit) it)",
            text,
        )
    )


@tool
def get_service_request_requirements(
    operation: ServiceRequestOperation,
    runtime: ToolRuntime[AgentRuntimeContext, AgentState],
) -> dict[str, Any]:
    """Get the authoritative writable fields and rules for one Service Request operation.

    This is read-only metadata. Call it before validating a proposal or changing a
    persisted Service Request.
    """

    return runtime.context.backend.get_requirements(operation)


@tool
def resolve_service_location(
    location_kind: LocationKind,
    runtime: ToolRuntime[AgentRuntimeContext, AgentState],
    building_reference: str = "",
    unit_numbers: list[str] | None = None,
) -> dict[str, Any]:
    """Resolve a building and optional units inside the authenticated workspace.

    Use building for common-area work, unit for one in-unit issue, and
    multiple_units for issues affecting more than one unit. This tool never creates
    or edits a Service Request.
    """

    return runtime.context.backend.resolve_location(
        runtime.context,
        building_reference=building_reference,
        unit_numbers=unit_numbers or [],
        location_kind=location_kind,
    )


@tool
def validate_service_request_proposal(
    collected_fields: dict[str, Any],
    location_receipt: str,
    requirements_version: str,
    runtime: ToolRuntime[AgentRuntimeContext, AgentState],
) -> dict[str, Any]:
    """Validate a complete Service Request proposal without saving it.

    Unknown fields must be omitted rather than represented with a sentinel value.
    The returned validation receipt is required to create or update a proposal.
    """

    return runtime.context.backend.validate_proposal(
        runtime.context,
        collected_fields=collected_fields,
        location_receipt=location_receipt,
        requirements_version=requirements_version,
    )


@tool
def read_service_request_proposal(
    proposal_id: str,
    runtime: ToolRuntime[AgentRuntimeContext, AgentState],
) -> dict[str, Any]:
    """Read one exact Service Request proposal before editing or confirming it.

    This tool performs no search and does not treat a visible object as proof of
    authorization.
    """

    return runtime.context.backend.read_proposal(runtime.context, proposal_id)


@tool
def upsert_service_request_proposal(
    validation_receipt: str,
    idempotency_key: str,
    runtime: ToolRuntime[AgentRuntimeContext, AgentState],
    proposal_id: str | None = None,
    expected_version: int | None = None,
) -> Command:
    """Create or update a reviewable Service Request proposal.

    This changes proposal/session state only. It never creates a persisted
    BuildingOS Service Request. Updates require the exact proposal ID and version.
    """

    result = runtime.context.backend.upsert_proposal(
        runtime.context,
        proposal_id=proposal_id,
        expected_version=expected_version,
        validation_receipt=validation_receipt,
        idempotency_key=idempotency_key,
    )
    if not result["ok"]:
        return _tool_command(runtime, result)

    internal_confirmation = result["data"].pop("_confirmation")
    proposal = result["data"]["proposal"]
    current = runtime.state.get("active_task")
    expected_operation = "edit_proposal" if proposal_id else "create_proposal"
    same_task = bool(
        current
        and current.get("intent", {}).get("domain") == "service_request"
        and current.get("intent", {}).get("operation") == expected_operation
    )
    if same_task:
        task = ActiveTask.model_validate(current)
        original_request = task.original_request
        intent = task.intent
    else:
        original_request = _latest_user_text(runtime.state)
        intent = TaskIntent(
            request_type="command_request",
            domain="service_request",
            operation=expected_operation,
        )
    canonical_fields = copy.deepcopy(proposal["fields"])
    location = canonical_fields.pop("location", {})
    task = ActiveTask(
        task_id=(
            current.get("task_id")
            if same_task
            else f"task_{uuid.uuid4().hex[:12]}"
        ),
        status="ready_for_review",
        intent=intent,
        original_request=original_request,
        collected_fields=canonical_fields,
        missing_fields=[],
        last_question="Would you like me to create this Service Request?",
        resolved_refs={},
        artifact=TaskArtifact(
            kind="service_request_proposal",
            proposal_id=proposal["object_id"],
            proposal_version=proposal["version"],
            validation_receipt=validation_receipt,
        ),
    )
    if location:
        task.collected_fields["location"] = location

    revision = int(runtime.state.get("active_task_revision", 0)) + 1
    ui_event = {"type": "upsert_object", "object": proposal}
    return _tool_command(
        runtime,
        result,
        active_task=task.model_dump(mode="json"),
        active_task_revision=revision,
        pending_confirmation=internal_confirmation,
        ui_events=[ui_event],
    )


@tool
def create_service_request(
    proposal_id: str,
    expected_proposal_version: int,
    idempotency_key: str,
    runtime: ToolRuntime[AgentRuntimeContext, AgentState],
) -> Command:
    """Create one persisted Service Request from a reviewed proposal.

    Call this only after the user explicitly confirms the current proposal. The
    confirmation receipt is injected by the runtime and is not a model argument.
    This tool does not delete or perform a separate publish transition.
    """

    if not _is_explicit_confirmation(runtime.state):
        return _tool_command(
            runtime,
            _failure(
                "CONFIRMATION_REQUIRED",
                "Ask the user to explicitly confirm the current proposal before creating it.",
                suggested_action="ask_user",
            ),
        )

    result = runtime.context.backend.create_service_request(
        runtime.context,
        proposal_id=proposal_id,
        expected_proposal_version=expected_proposal_version,
        confirmation=runtime.state.get("pending_confirmation"),
        idempotency_key=idempotency_key,
    )
    if not result["ok"]:
        return _tool_command(runtime, result)

    service_request = result["data"]["service_request"]
    current = runtime.state.get("active_task")
    revision = int(runtime.state.get("active_task_revision", 0)) + 1
    state_updates: dict[str, Any] = {
        "active_task_revision": revision,
        "pending_confirmation": None,
        "ui_events": [
            {
                "type": "replace_proposal_with_service_request",
                "proposal_id": proposal_id,
                "object": service_request,
            }
        ],
    }
    if current:
        task = ActiveTask.model_validate(current)
        task.status = "completed"
        task.last_question = ""
        task.target = TaskTarget(
            object_type="service_request",
            object_id=service_request["_id"],
            object_version=int(service_request.get("version", 1)),
        )
        task.artifact = TaskArtifact(kind="service_request")
        state_updates["active_task"] = task.model_dump(mode="json")
    return _tool_command(runtime, result, **state_updates)


@tool
def read_service_request(
    object_id: str,
    runtime: ToolRuntime[AgentRuntimeContext, AgentState],
) -> dict[str, Any]:
    """Read one exact persisted Service Request before editing it.

    This tool performs no search. It validates type, workspace, and access.
    """

    return runtime.context.backend.read_service_request(runtime.context, object_id)


@tool
def update_service_request(
    object_id: str,
    expected_version: int,
    changes: dict[str, Any],
    idempotency_key: str,
    runtime: ToolRuntime[AgentRuntimeContext, AgentState],
    location_receipt: str | None = None,
) -> Command:
    """Apply an explicit allowlisted patch to one persisted Service Request.

    Omitted fields are preserved and null does not mean delete. This tool cannot
    create, delete, or perform another lifecycle transition.
    """

    result = runtime.context.backend.update_service_request(
        runtime.context,
        object_id=object_id,
        expected_version=expected_version,
        changes=changes,
        location_receipt=location_receipt,
        idempotency_key=idempotency_key,
    )
    if not result["ok"]:
        return _tool_command(runtime, result)

    service_request = result["data"]["service_request"]
    current = runtime.state.get("active_task")
    revision = int(runtime.state.get("active_task_revision", 0)) + 1
    state_updates: dict[str, Any] = {
        "active_task_revision": revision,
        "ui_events": [{"type": "upsert_object", "object": service_request}],
    }
    if current:
        task = ActiveTask.model_validate(current)
        task.status = "completed"
        task.last_question = ""
        task.target = TaskTarget(
            object_type="service_request",
            object_id=object_id,
            object_version=int(service_request.get("version", expected_version + 1)),
        )
        state_updates["active_task"] = task.model_dump(mode="json")
    return _tool_command(runtime, result, **state_updates)


@tool
def transition_active_task(
    action: Literal["start", "patch", "complete", "cancel"],
    expected_revision: int,
    runtime: ToolRuntime[AgentRuntimeContext, AgentState],
    status: TaskStatus | None = None,
    request_type: RequestType | None = None,
    domain: str | None = None,
    operation: str | None = None,
    original_request: str | None = None,
    collected_fields: dict[str, Any] | None = None,
    location_receipt: str | None = None,
    missing_fields: list[str] | None = None,
    last_question: str | None = None,
    target: TaskTarget | None = None,
    artifact: TaskArtifact | None = None,
) -> Command:
    """Persist a bounded conversational task transition.

    Use this before a final clarification or business-assistance response. Starting
    a task never merges the prior task. Patching requires the current state revision.
    This tool changes conversation state only, never proposals or product records.
    """

    current_revision = int(runtime.state.get("active_task_revision", 0))
    if expected_revision != current_revision:
        return _tool_command(
            runtime,
            _failure(
                "STATE_VERSION_CONFLICT",
                "The active task changed. Re-read the current task before updating it.",
                suggested_action="reload",
            ),
        )

    current_raw = runtime.state.get("active_task")
    if action == "start":
        if not request_type or not domain or not operation:
            return _tool_command(
                runtime,
                _failure(
                    "INVALID_TASK_TRANSITION",
                    "Starting a task requires request_type, domain, and operation.",
                ),
            )
        task = ActiveTask(
            task_id=f"task_{uuid.uuid4().hex[:12]}",
            status=status or "collecting",
            intent=TaskIntent(
                request_type=request_type,
                domain=domain,
                operation=operation,
            ),
            original_request=original_request or _latest_user_text(runtime.state),
            collected_fields=collected_fields or {},
            missing_fields=missing_fields or [],
            last_question=last_question or "",
            target=target,
            resolved_refs={"location_receipt": location_receipt},
            artifact=artifact or TaskArtifact(),
        )
    else:
        if not current_raw:
            return _tool_command(
                runtime,
                _failure(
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
            if location_receipt is not None:
                task.resolved_refs["location_receipt"] = location_receipt
            if missing_fields is not None:
                task.missing_fields = missing_fields
            if last_question is not None:
                task.last_question = last_question
            if target is not None:
                task.target = target
            if artifact is not None:
                task.artifact = artifact
        else:
            return _tool_command(
                runtime,
                _failure("INVALID_TASK_TRANSITION", f"Unsupported task action: {action}."),
            )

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
    return _tool_command(
        runtime,
        result,
        active_task=task.model_dump(mode="json"),
        active_task_revision=new_revision,
    )


AGENT_TOOLS = [
    get_service_request_requirements,
    resolve_service_location,
    validate_service_request_proposal,
    read_service_request_proposal,
    upsert_service_request_proposal,
    create_service_request,
    read_service_request,
    update_service_request,
    transition_active_task,
]
