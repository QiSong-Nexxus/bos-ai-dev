from __future__ import annotations

import threading
import unittest

from langchain.messages import AIMessage

from bos_agent.domains import create_placeholder_backend

from ui.server import APIError, AgentApplication


class CapturingGraph:
    def __init__(self) -> None:
        self.context = None
        self.config = None

    def invoke(self, state, *, config, context):
        self.context = context
        self.config = config
        return {
            "messages": [*state["messages"], AIMessage(content="Done")],
            "ui_events": [],
        }


def application(graph=None) -> AgentApplication:
    value = AgentApplication.__new__(AgentApplication)
    value.backend = create_placeholder_backend()
    value.graph = graph or CapturingGraph()
    value._locks = {}
    value._locks_guard = threading.Lock()
    return value


def sample_draft(version: int) -> dict:
    return {
        "object_id": "draft_sr_api_test",
        "object_type": "service_request",
        "lifecycle": "ui_draft",
        "version": version,
        "fields": {
            "title": "Leaking sink",
            "category": "plumbing",
            "issueArea": "kitchen",
        },
    }


class AgentApplicationTests(unittest.TestCase):
    def test_chat_passes_selected_draft_as_runtime_context(self) -> None:
        graph = CapturingGraph()
        app = application(graph)

        result = app.chat(
            {
                "message": "Only include Jessica Brown",
                "conversation_id": "conversation_api_test",
                "attachments": [],
                "visible_objects": [
                    {
                        **sample_draft(1),
                        "untrusted_extra": "must not enter runtime context",
                    }
                ],
                "selected_object_id": "draft_sr_api_test",
            }
        )

        self.assertEqual(result["message"], "Done")
        self.assertEqual(graph.context.selected_object_id, "draft_sr_api_test")
        self.assertEqual(
            graph.context.visible_objects,
            (
                {
                    "object_id": "draft_sr_api_test",
                    "object_type": "service_request",
                    "lifecycle": "ui_draft",
                    "version": 1,
                },
            ),
        )
        self.assertEqual(
            graph.config["configurable"]["thread_id"],
            "conversation_api_test",
        )

    def test_get_authoritative_agent_draft(self) -> None:
        app = application()
        app.backend.service("service_request").ui_drafts.seed_draft(
            "workspace_demo",
            sample_draft(1),
        )
        loaded = app.get_draft("draft_sr_api_test")

        self.assertEqual(loaded["draft"]["version"], 1)

    def test_put_draft_is_a_placeholder(self) -> None:
        app = application()

        with self.assertRaises(APIError) as raised:
            app.put_draft(
                "draft_sr_api_test",
                {"expected_version": None, "draft": sample_draft(1)},
            )

        self.assertEqual(raised.exception.status, 501)

    def test_selected_draft_must_be_visible(self) -> None:
        app = application()

        with self.assertRaisesRegex(ValueError, "must be included"):
            app.chat(
                {
                    "message": "Edit this draft",
                    "visible_objects": [],
                    "selected_object_id": "draft_sr_api_test",
                }
            )


if __name__ == "__main__":
    unittest.main()
