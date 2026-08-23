"""Service Request draft domain: prompt policy, tools, and registration."""

import copy
import uuid
from typing import Any, Literal

from langchain.tools import ToolRuntime, tool
from langgraph.types import Command

from bos_agent.domains.base import DomainModule
from bos_agent.schemas import (
    ActiveTask,
    AgentRuntimeContext,
    AgentState,
    TaskArtifact,
    TaskIntent,
    TaskTarget,
)
from bos_agent.tools import latest_user_text, tool_command, tool_failure


Runtime = ToolRuntime[AgentRuntimeContext, AgentState]
DraftOperation = Literal["create_draft", "edit_draft"]
LocationKind = Literal["building", "unit", "multiple_units"]


SERVICE_REQUEST_INSTRUCTIONS = """
SERVICE REQUEST DRAFT DOMAIN

Supported operations are create_draft and edit_draft. The agent can prepare a UI
draft, but it can never save, submit, publish, approve, dispatch, or delete a Service
Request. Those actions belong to the application UI and its authenticated APIs.

def create_or_edit_service_request_draft():
    1. Call get_service_request_draft_requirements for the intended operation.
    2. For an edit, call read_service_request_draft first. Preserve every field the
       user did not explicitly change.
    3. Determine location_kind:
       - building: common-area issue; no unit required
       - unit: one in-unit issue
       - multiple_units: issue affecting two or more units
    4. Resolve a new or changed location with resolve_service_request_location.
       Reuse the current task's location receipt when the location did not change.
    5. Validate the complete candidate with validate_service_request_draft. Candidate
       fields are title, requestDetails, type, and issueArea. Omit unknown values.
    6. If validation reports missing or invalid fields, save awaiting_user_input task
       state and ask one concise question covering those fields.
    7. On valid create, call create_service_request_draft.
    8. On valid edit, call update_service_request_draft with the exact draft ID and
       version returned by read_service_request_draft.
    9. Tell the user the draft is ready to review in the UI. Never call it saved or
       published and never ask for confirmation to merely display the draft.

Visible objects help resolve references such as "this draft" but never grant
permission. If more than one draft could be the target, ask the user to choose.
"""


def _draft_id(value: dict[str, Any]) -> str:
    return str(value.get("object_id") or value.get("_id") or "")


def _find_draft(runtime: Runtime, draft_id: str) -> dict[str, Any] | None:
    # Current UI context wins over the checkpoint snapshot because the user may
    # have edited the draft directly between agent turns.
    for visible in runtime.context.visible_objects:
        if not isinstance(visible, dict) or _draft_id(visible) != draft_id:
            continue
        if visible.get("object_type") != "service_request":
            continue
        if visible.get("lifecycle") not in {"ui_draft", "draft"}:
            continue
        return copy.deepcopy(visible)

    active = runtime.state.get("active_task") or {}
    artifact = active.get("artifact") or {}
    active_draft = artifact.get("draft")
    if isinstance(active_draft, dict) and _draft_id(active_draft) == draft_id:
        return copy.deepcopy(active_draft)
    return None


def _draft_task(
    runtime: Runtime,
    *,
    operation: DraftOperation,
    draft: dict[str, Any],
    validation_receipt: str,
    resolved_refs: dict[str, str | None],
) -> ActiveTask:
    current = runtime.state.get("active_task")
    current_artifact = (current or {}).get("artifact") or {}
    same_task = bool(
        current
        and current.get("intent", {}).get("domain") == "service_request"
        and (
            current.get("intent", {}).get("operation") == operation
            or current_artifact.get("draft_id") == draft["object_id"]
        )
    )
    fields = copy.deepcopy(draft["fields"])
    location = fields.get("location", {})
    return ActiveTask(
        task_id=(
            current["task_id"] if same_task else f"task_{uuid.uuid4().hex[:12]}"
        ),
        status="ready_for_review",
        intent=TaskIntent(
            request_type="command_request",
            domain="service_request",
            operation=operation,
        ),
        original_request=(
            current["original_request"]
            if same_task
            else latest_user_text(runtime.state)
        ),
        collected_fields=fields,
        missing_fields=[],
        last_question="",
        target=TaskTarget(
            object_type="service_request_draft",
            object_id=draft["object_id"],
            object_version=draft["version"],
        ),
        resolved_refs=resolved_refs
        or {"building_id": location.get("building", {}).get("id")},
        artifact=TaskArtifact(
            kind="draft",
            domain="service_request",
            draft_id=draft["object_id"],
            draft_version=draft["version"],
            draft=draft,
            validation_receipt=validation_receipt,
        ),
    )


@tool
def get_service_request_draft_requirements(
    operation: DraftOperation,
    runtime: Runtime,
) -> dict[str, Any]:
    """Read the authoritative fields and rules for a Service Request UI draft."""

    return runtime.context.backend.service_requests.get_service_request_requirements(
        operation
    )


@tool
def resolve_service_request_location(
    location_kind: LocationKind,
    runtime: Runtime,
    building_reference: str = "",
    unit_numbers: list[str] | None = None,
) -> dict[str, Any]:
    """Resolve accessible building and unit references for a Service Request draft.

    This is read-only and cannot create, edit, save, or publish a product object.
    """

    return runtime.context.backend.service_requests.resolve_service_location(
        runtime.context,
        building_reference=building_reference,
        unit_numbers=unit_numbers or [],
        location_kind=location_kind,
    )


@tool
def validate_service_request_draft(
    collected_fields: dict[str, Any],
    location_receipt: str,
    requirements_version: str,
    runtime: Runtime,
) -> dict[str, Any]:
    """Validate and canonicalize a complete Service Request draft without saving it."""

    return runtime.context.backend.service_requests.validate_service_request_draft(
        runtime.context,
        collected_fields=collected_fields,
        location_receipt=location_receipt,
        requirements_version=requirements_version,
    )


@tool
def read_service_request_draft(
    draft_id: str,
    runtime: Runtime,
) -> dict[str, Any]:
    """Read one exact Service Request draft from current task/UI context; never search."""

    if not runtime.context.has_capability("service_request.edit_draft"):
        return tool_failure(
            "DRAFT_NOT_FOUND_OR_INACCESSIBLE",
            "The Service Request draft could not be found or accessed.",
        )
    draft = _find_draft(runtime, draft_id)
    if draft is None:
        return tool_failure(
            "DRAFT_NOT_FOUND_OR_INACCESSIBLE",
            "The Service Request draft could not be found or accessed.",
        )
    return {
        "ok": True,
        "data": {
            "draft": draft,
            "version": int(draft.get("version", 1)),
            "allowed_agent_actions": ["edit_draft"],
            "ui_owned_actions": ["save", "publish"],
        },
        "error": None,
        "meta": {"request_id": f"req_{uuid.uuid4().hex[:12]}", "tool_version": "2"},
        "message": "The Service Request draft was loaded from the UI context.",
    }


@tool
def create_service_request_draft(
    validation_receipt: str,
    runtime: Runtime,
) -> Command:
    """Create a reviewable Service Request UI draft; never save or publish it."""

    current = runtime.state.get("active_task")
    same_task = bool(
        current
        and current.get("intent", {}).get("domain") == "service_request"
        and current.get("intent", {}).get("operation") == "create_draft"
    )
    task_id = (
        current["task_id"] if same_task else f"task_{uuid.uuid4().hex[:12]}"
    )
    draft_id = f"draft_sr_{task_id.removeprefix('task_')}"
    result = runtime.context.backend.service_requests.render_service_request_draft(
        runtime.context,
        operation="create_draft",
        validation_receipt=validation_receipt,
        draft_id=draft_id,
        version=1,
    )
    if not result["ok"]:
        return tool_command(runtime, result)

    draft = result["data"]["draft"]
    task = _draft_task(
        runtime,
        operation="create_draft",
        draft=draft,
        validation_receipt=validation_receipt,
        resolved_refs=result["data"]["resolved_refs"],
    )
    # Keep the task ID used to derive the deterministic draft ID.
    task.task_id = task_id
    revision = int(runtime.state.get("active_task_revision", 0)) + 1
    return tool_command(
        runtime,
        result,
        active_task=task.model_dump(mode="json"),
        active_task_revision=revision,
        ui_events=[
            {
                "type": "upsert_draft",
                "domain": "service_request",
                "draft": draft,
            }
        ],
    )


@tool
def update_service_request_draft(
    draft_id: str,
    expected_version: int,
    validation_receipt: str,
    runtime: Runtime,
) -> Command:
    """Replace one exact UI draft with a validated revision; never save or publish."""

    existing = _find_draft(runtime, draft_id)
    if existing is None:
        return tool_command(
            runtime,
            tool_failure(
                "DRAFT_NOT_FOUND_OR_INACCESSIBLE",
                "The Service Request draft could not be found or accessed.",
            ),
        )
    if int(existing.get("version", 1)) != expected_version:
        return tool_command(
            runtime,
            tool_failure(
                "DRAFT_VERSION_CONFLICT",
                "The visible draft changed. Reload it before applying the edit.",
                suggested_action="reload",
            ),
        )

    result = runtime.context.backend.service_requests.render_service_request_draft(
        runtime.context,
        operation="edit_draft",
        validation_receipt=validation_receipt,
        draft_id=draft_id,
        version=expected_version + 1,
    )
    if not result["ok"]:
        return tool_command(runtime, result)

    draft = result["data"]["draft"]
    task = _draft_task(
        runtime,
        operation="edit_draft",
        draft=draft,
        validation_receipt=validation_receipt,
        resolved_refs=result["data"]["resolved_refs"],
    )
    revision = int(runtime.state.get("active_task_revision", 0)) + 1
    return tool_command(
        runtime,
        result,
        active_task=task.model_dump(mode="json"),
        active_task_revision=revision,
        ui_events=[
            {
                "type": "upsert_draft",
                "domain": "service_request",
                "draft": draft,
            }
        ],
    )


SERVICE_REQUEST_TOOLS = (
    get_service_request_draft_requirements,
    resolve_service_request_location,
    validate_service_request_draft,
    read_service_request_draft,
    create_service_request_draft,
    update_service_request_draft,
)

SERVICE_REQUEST_DOMAIN = DomainModule(
    key="service_request",
    display_name="Service Request",
    instructions=SERVICE_REQUEST_INSTRUCTIONS,
    tools=SERVICE_REQUEST_TOOLS,
)
