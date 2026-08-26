"""Local runtime helpers and placeholder authorization context."""

from __future__ import annotations

from bos_agent.backend import Backend
from bos_agent.schemas import AgentRuntimeContext


# PLACEHOLDER: replace this factory with authenticated BuildingOS context loading.
def create_demo_context(
    backend: Backend,
    *,
    conversation_id: str,
) -> AgentRuntimeContext:
    return AgentRuntimeContext(
        actor_id="pm_demo",
        actor_name="Demo Property Manager",
        workspace_id="workspace_demo",
        conversation_id=conversation_id,
        timezone="America/Toronto",
        permitted_building_ids=frozenset({"BLDG-001", "BLDG-002"}),
        capabilities=frozenset(
            {
                "service_request.create_draft",
                "service_request.edit_draft",
                "invoice.create_draft",
                "invoice.edit_draft",
            }
        ),
        backend=backend,
    )
