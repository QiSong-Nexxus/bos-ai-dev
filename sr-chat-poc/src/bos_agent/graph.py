"""LangGraph assembly for the BuildingOS tool-calling agent."""

from __future__ import annotations

import json
from typing import Any, Literal

from langchain.messages import AIMessage, SystemMessage
from langchain_openrouter import ChatOpenRouter
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.runtime import Runtime

from bos_agent.domains import DEFAULT_DOMAIN_REGISTRY, DomainRegistry
from bos_agent.prompt import build_system_prompt
from bos_agent.schemas import AgentRuntimeContext, AgentState
from bos_agent.scope import (
    OUT_OF_SCOPE_RESPONSE,
    build_scope_classifier,
    classify_scope,
)
from bos_agent.settings import Settings
from bos_agent.tools import CORE_TOOLS


def _safe_tool_error(_: Exception) -> str:
    """Return a model-actionable message without exposing backend internals."""

    return json.dumps(
        {
            "ok": False,
            "data": None,
            "error": {
                "code": "TOOL_EXECUTION_ERROR",
                "message": (
                    "The operation could not be completed because the tool input "
                    "or execution failed. Correct the input once; if it fails "
                    "again, explain that the operation is temporarily unavailable."
                ),
                "retryable": False,
                "suggested_action": "correct_once_then_stop",
            },
        }
    )


def build_openrouter_model(settings: Settings) -> ChatOpenRouter:
    """Create the multimodal agent with provider and model failover."""

    settings.require_api_key()
    model_kwargs: dict[str, Any] = {}
    if settings.main_fallback_models:
        model_kwargs["models"] = list(settings.main_fallback_models)

    return ChatOpenRouter(
        model=settings.main_model,
        api_key=settings.openrouter_api_key,
        temperature=1.0,
        max_tokens=settings.main_max_output_tokens,
        reasoning={"effort": settings.main_reasoning_effort},
        openrouter_provider=settings.provider_routing(),
        model_kwargs=model_kwargs,
        plugins=[
            {
                "id": "file-parser",
                "pdf": {"engine": settings.pdf_engine},
            }
        ],
        timeout=settings.timeout_seconds * 1000,
        max_retries=settings.max_retries,
    )


def build_agent_graph(
    settings: Settings,
    *,
    checkpointer: Any | None = None,
    model: Any | None = None,
    scope_classifier: Any | None = None,
    domain_registry: DomainRegistry | None = None,
) -> Any:
    """Compile the BuildingOS agent graph.

    model is injectable so tests can substitute a deterministic chat model.
    """

    registry = domain_registry or DEFAULT_DOMAIN_REGISTRY
    agent_tools = [*CORE_TOOLS, *registry.tools]
    chat_model = model or build_openrouter_model(settings)
    classifier = scope_classifier or build_scope_classifier(settings)
    model_with_tools = chat_model.bind_tools(agent_tools)

    def prepare_turn(_: AgentState) -> dict[str, Any]:
        return {"ui_events": [], "scope_decision": None}

    def scope_guard(state: AgentState) -> dict[str, Any]:
        decision = classify_scope(
            classifier,
            state,
            domain_catalog=registry.catalog,
        )
        return {"scope_decision": decision}

    def route_scope(state: AgentState) -> Literal["allowed", "rejected"]:
        if state.get("scope_decision") in {
            "in_scope",
            "active_task_continuation",
        }:
            return "allowed"
        return "rejected"

    def reject_scope(_: AgentState) -> dict[str, Any]:
        return {"messages": [AIMessage(content=OUT_OF_SCOPE_RESPONSE)]}

    def call_agent(
        state: AgentState,
        runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        system_message = SystemMessage(
            content=build_system_prompt(
                runtime.context,
                state,
                domain_catalog=registry.catalog,
                domain_instructions=registry.instructions,
            )
        )
        response = model_with_tools.invoke(
            [system_message, *state.get("messages", [])]
        )
        return {"messages": [response]}

    builder = StateGraph(AgentState, context_schema=AgentRuntimeContext)
    builder.add_node("prepare_turn", prepare_turn)
    builder.add_node("scope_guard", scope_guard)
    builder.add_node("out_of_scope", reject_scope)
    builder.add_node("agent", call_agent)
    builder.add_node(
        "tools",
        ToolNode(
            agent_tools,
            handle_tool_errors=_safe_tool_error,
        ),
    )
    builder.add_edge(START, "prepare_turn")
    builder.add_edge("prepare_turn", "scope_guard")
    builder.add_conditional_edges(
        "scope_guard",
        route_scope,
        {"allowed": "agent", "rejected": "out_of_scope"},
    )
    builder.add_edge("out_of_scope", END)
    builder.add_conditional_edges("agent", tools_condition)
    builder.add_edge("tools", "agent")
    return builder.compile(checkpointer=checkpointer or InMemorySaver())
