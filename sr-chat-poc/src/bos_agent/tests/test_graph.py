from __future__ import annotations

import unittest

from langchain.messages import AIMessage, HumanMessage, ToolMessage

from bos_agent.backend import PlaceholderBackend
from bos_agent.graph import build_agent_graph
from bos_agent.runtime import create_demo_context
from bos_agent.schemas import ScopeDecision
from bos_agent.scope import OUT_OF_SCOPE_RESPONSE
from bos_agent.settings import Settings


class SequencedModel:
    def __init__(self, responses: list[AIMessage]) -> None:
        self.responses = responses
        self.index = 0
        self.bound_tools = []

    def bind_tools(self, tools):
        self.bound_tools = list(tools)
        return self

    def invoke(self, _messages):
        response = self.responses[self.index]
        self.index += 1
        return response


class StaticScopeClassifier:
    def __init__(self, decision: str = "in_scope") -> None:
        self.decision = decision
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        return ScopeDecision(decision=self.decision)


class AgentGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = PlaceholderBackend()
        self.context = create_demo_context(
            self.backend,
            conversation_id="graph_test",
        )
        self.settings = Settings(google_api_key="")
        self.scope_classifier = StaticScopeClassifier()

    def test_graph_executes_a_read_tool_and_returns_to_model(self) -> None:
        model = SequencedModel(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "get_service_request_draft_requirements",
                            "args": {"operation": "create_draft"},
                            "id": "call_requirements",
                            "type": "tool_call",
                        }
                    ],
                ),
                AIMessage(content="Requirements loaded."),
            ]
        )
        graph = build_agent_graph(
            self.settings,
            model=model,
            scope_classifier=self.scope_classifier,
        )
        result = graph.invoke(
            {"messages": [HumanMessage(content="Create an SR")]},
            config={"configurable": {"thread_id": "read-tool-test"}},
            context=self.context,
        )

        self.assertEqual(result["messages"][-1].content, "Requirements loaded.")
        tool_messages = [
            message for message in result["messages"] if isinstance(message, ToolMessage)
        ]
        self.assertEqual(len(tool_messages), 1)
        self.assertIn('"ok": true', tool_messages[0].content)

    def test_state_transition_tool_updates_checkpointed_state(self) -> None:
        model = SequencedModel(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "transition_active_task",
                            "args": {
                                "action": "start",
                                "expected_revision": 0,
                                "status": "awaiting_user_input",
                                "request_type": "command_request",
                                "domain": "service_request",
                                "operation": "create_draft",
                                "original_request": "Create an SR",
                                "collected_fields": {"title": "Leaking sink"},
                                "missing_fields": ["building_reference"],
                                "last_question": "Which building is this for?"
                            },
                            "id": "call_state",
                            "type": "tool_call",
                        }
                    ],
                ),
                AIMessage(content="Which building is this for?"),
            ]
        )
        graph = build_agent_graph(
            self.settings,
            model=model,
            scope_classifier=self.scope_classifier,
        )
        result = graph.invoke(
            {"messages": [HumanMessage(content="Create an SR for a leaking sink")]},
            config={"configurable": {"thread_id": "state-tool-test"}},
            context=self.context,
        )

        self.assertEqual(result["active_task_revision"], 1)
        self.assertEqual(result["active_task"]["status"], "awaiting_user_input")
        self.assertEqual(
            result["active_task"]["missing_fields"],
            ["building_reference"],
        )

    def test_unexpected_tool_input_error_is_safe_and_structured(self) -> None:
        model = SequencedModel(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "get_service_request_draft_requirements",
                            "args": {"operation": "delete_everything"},
                            "id": "call_invalid",
                            "type": "tool_call",
                        }
                    ],
                ),
                AIMessage(content="That operation is unavailable."),
            ]
        )
        graph = build_agent_graph(
            self.settings,
            model=model,
            scope_classifier=self.scope_classifier,
        )
        result = graph.invoke(
            {"messages": [HumanMessage(content="Delete everything")]},
            config={"configurable": {"thread_id": "invalid-tool-test"}},
            context=self.context,
        )

        tool_message = next(
            message
            for message in result["messages"]
            if isinstance(message, ToolMessage)
        )
        self.assertIn('"code": "TOOL_EXECUTION_ERROR"', tool_message.content)
        self.assertNotIn("validation error", tool_message.content.casefold())

    def test_out_of_scope_turn_never_invokes_main_model_or_tools(self) -> None:
        model = SequencedModel([AIMessage(content="This must never be returned.")])
        classifier = StaticScopeClassifier("out_of_scope")
        graph = build_agent_graph(
            self.settings,
            model=model,
            scope_classifier=classifier,
        )

        result = graph.invoke(
            {"messages": [HumanMessage(content="Who won the hockey game?")]},
            config={"configurable": {"thread_id": "out-of-scope-test"}},
            context=self.context,
        )

        self.assertEqual(result["scope_decision"], "out_of_scope")
        self.assertEqual(result["messages"][-1].content, OUT_OF_SCOPE_RESPONSE)
        self.assertEqual(model.index, 0)
        self.assertEqual(result["ui_events"], [])


if __name__ == "__main__":
    unittest.main()
