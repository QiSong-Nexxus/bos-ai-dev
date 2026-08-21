"""Local runtime helpers and placeholder authorization context."""

from __future__ import annotations

from bos_agent.backend import PlaceholderBackend
from bos_agent.schemas import AgentRuntimeContext


# PLACEHOLDER: replace this factory with authenticated BuildingOS context loading.
def create_demo_context(
    backend: PlaceholderBackend,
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
                "service_request.create_proposal",
                "service_request.edit_proposal",
                "service_request.create_service_request",
                "service_request.edit_service_request",
            }
        ),
        backend=backend,
    )
