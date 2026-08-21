"""LangGraph assembly for the BuildingOS tool-calling agent."""

from __future__ import annotations

import json
from typing import Any

from langchain.messages import SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.runtime import Runtime

from bos_agent.prompt import build_system_prompt
from bos_agent.schemas import AgentRuntimeContext, AgentState
from bos_agent.settings import Settings
from bos_agent.tools import AGENT_TOOLS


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


def build_gemini_model(settings: Settings) -> ChatGoogleGenerativeAI:
    """Create the configured Gemini chat model."""

    settings.require_api_key()
    return ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        api_key=settings.google_api_key,
        thinking_level=settings.gemini_thinking_level,
        timeout=settings.gemini_timeout_seconds,
        max_retries=settings.gemini_max_retries,
    )


def build_agent_graph(
    settings: Settings,
    *,
    checkpointer: Any | None = None,
    model: Any | None = None,
) -> Any:
    """Compile the BuildingOS agent graph.

    model is injectable so tests can substitute a deterministic chat model.
    """

    chat_model = model or build_gemini_model(settings)
    model_with_tools = chat_model.bind_tools(AGENT_TOOLS)

    def prepare_turn(_: AgentState) -> dict[str, Any]:
        return {"ui_events": []}

    def call_agent(
        state: AgentState,
        runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        system_message = SystemMessage(
            content=build_system_prompt(runtime.context, state)
        )
        response = model_with_tools.invoke(
            [system_message, *state.get("messages", [])]
        )
        return {"messages": [response]}

    builder = StateGraph(AgentState, context_schema=AgentRuntimeContext)
    builder.add_node("prepare_turn", prepare_turn)
    builder.add_node("agent", call_agent)
    builder.add_node(
        "tools",
        ToolNode(
            AGENT_TOOLS,
            handle_tool_errors=_safe_tool_error,
        ),
    )
    builder.add_edge(START, "prepare_turn")
    builder.add_edge("prepare_turn", "agent")
    builder.add_conditional_edges("agent", tools_condition)
    builder.add_edge("tools", "agent")
    return builder.compile(checkpointer=checkpointer or InMemorySaver())
