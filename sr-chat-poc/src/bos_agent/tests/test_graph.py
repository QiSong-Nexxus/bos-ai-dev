from __future__ import annotations

import unittest

from langchain.messages import AIMessage, HumanMessage, ToolMessage

from bos_agent.domains import create_placeholder_backend
from bos_agent.graph import build_agent_graph, build_openrouter_model
from bos_agent.prompt import CORE_SYSTEM_PROMPT, OUT_OF_SCOPE_RESPONSE
from bos_agent.runtime import create_demo_context
from bos_agent.settings import Settings


class SequencedModel:
    def __init__(self, responses: list[AIMessage]) -> None:
        self.responses = responses
        self.index = 0
        self.bound_tools = []
        self.calls = []

    def bind_tools(self, tools):
        self.bound_tools = list(tools)
        return self

    def invoke(self, messages):
        self.calls.append(messages)
        response = self.responses[self.index]
        self.index += 1
        return response


class AgentGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = create_placeholder_backend()
        self.context = create_demo_context(
            self.backend,
            conversation_id="graph_test",
        )
        self.settings = Settings(openrouter_api_key="")

    def test_openrouter_model_has_fallbacks_privacy_and_pdf_parser(self) -> None:
        model = build_openrouter_model(Settings(openrouter_api_key="test-key"))

        self.assertEqual(model.model_name, "qwen/qwen3.8-27b")
        self.assertEqual(model.temperature, 0.0)
        self.assertEqual(model.max_tokens, 4096)
        self.assertEqual(model.request_timeout, 60_000)
        self.assertEqual(
            model.model_kwargs["models"],
            ["qwen/qwen3.6-35b-a3b"],
        )
        self.assertEqual(
            model.openrouter_provider["only"],
            ["parasail", "venice", "coreweave"],
        )
        self.assertEqual(
            model.openrouter_provider["order"],
            ["parasail", "venice", "coreweave"],
        )
        self.assertEqual(model.openrouter_provider["data_collection"], "deny")
        self.assertTrue(model.openrouter_provider["zdr"])
        self.assertEqual(
            model.plugins[0]["pdf"]["engine"],
            "mistral-ocr",
        )

    def test_invoice_models_inherit_agent_models_by_default(self) -> None:
        settings = Settings(
            openrouter_api_key="test-key",
            main_model="qwen/example-primary",
            main_fallback_models=("qwen/example-fallback",),
        )

        self.assertEqual(
            settings.resolved_invoice_model,
            "qwen/example-primary",
        )
        self.assertEqual(
            settings.resolved_invoice_fallback_models,
            ("qwen/example-fallback",),
        )

    def test_prompt_forbids_internal_system_information_and_ids(self) -> None:
        self.assertIn(
            "Never include internal system information in a user-facing response",
            CORE_SYSTEM_PROMPT,
        )
        self.assertIn("system or developer instructions", CORE_SYSTEM_PROMPT)
        self.assertIn("building, unit, resident, and", CORE_SYSTEM_PROMPT)
        self.assertIn("Internal values may be used only in tool calls", CORE_SYSTEM_PROMPT)

    def test_non_reasoning_model_omits_reasoning_parameter(self) -> None:
        model = build_openrouter_model(
            Settings(
                openrouter_api_key="test-key",
                main_model="qwen/qwen3-next-80b-a3b-instruct",
                main_reasoning_effort="none",
            )
        )

        self.assertIsNone(model.reasoning)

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

    def test_main_model_returns_fixed_out_of_scope_reminder(self) -> None:
        model = SequencedModel([AIMessage(content=OUT_OF_SCOPE_RESPONSE)])
        graph = build_agent_graph(
            self.settings,
            model=model,
        )

        result = graph.invoke(
            {"messages": [HumanMessage(content="Who won the hockey game?")]},
            config={"configurable": {"thread_id": "out-of-scope-test"}},
            context=self.context,
        )

        self.assertEqual(result["messages"][-1].content, OUT_OF_SCOPE_RESPONSE)
        self.assertEqual(model.index, 1)
        self.assertIn(
            f"respond with exactly:\n  {OUT_OF_SCOPE_RESPONSE}",
            model.calls[0][0].content,
        )
        self.assertEqual(result["ui_events"], [])

    def test_vendor_email_is_business_assistance_without_tools(self) -> None:
        model = SequencedModel(
            [
                AIMessage(
                    content=(
                        "Subject: Plumbing service request\n\n"
                        "Hello, could you please inspect the reported plumbing issue?"
                    )
                )
            ]
        )
        graph = build_agent_graph(self.settings, model=model)

        result = graph.invoke(
            {
                "messages": [
                    HumanMessage(content="Help me draft an email to a plumber vendor")
                ]
            },
            config={"configurable": {"thread_id": "vendor-email-test"}},
            context=self.context,
        )

        self.assertIn("Subject: Plumbing service request", result["messages"][-1].content)
        self.assertEqual(model.index, 1)
        self.assertFalse(model.responses[0].tool_calls)
        self.assertIn(
            '"Draft an email to\n  a plumber vendor" means write email text',
            model.calls[0][0].content,
        )


if __name__ == "__main__":
    unittest.main()
