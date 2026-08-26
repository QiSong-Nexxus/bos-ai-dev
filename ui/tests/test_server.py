from __future__ import annotations

import threading
import unittest
import base64
from pathlib import Path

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

    def test_chat_stores_trusted_attachment_metadata_in_runtime(self) -> None:
        graph = CapturingGraph()
        app = application(graph)
        encoded = base64.b64encode(b"%PDF invoice").decode("ascii")

        app.chat(
            {
                "message": "Create an Invoice draft",
                "conversation_id": "conversation_invoice_upload",
                "attachments": [
                    {
                        "name": "invoice.pdf",
                        "type": "application/pdf",
                        "data": encoded,
                    }
                ],
            }
        )

        self.assertEqual(len(graph.context.attachments), 1)
        attachment = graph.context.attachments[0]
        self.assertEqual(attachment.file_name, "invoice.pdf")
        self.assertEqual(attachment.mime_type, "application/pdf")
        stored = app.backend.service("invoice").attachments.get(
            graph.context,
            attachment.attachment_id,
        )
        self.assertEqual(stored.data, b"%PDF invoice")

    def test_get_authoritative_invoice_draft(self) -> None:
        app = application()
        draft = {
            "object_id": "draft_inv_api_test",
            "object_type": "invoice",
            "lifecycle": "ui_draft",
            "version": 1,
            "fields": {"subject": "Test invoice"},
        }
        app.backend.ui_drafts.seed_draft("workspace_demo", draft)

        loaded = app.get_draft("draft_inv_api_test")

        self.assertEqual(loaded["draft"]["object_type"], "invoice")

    def test_static_ui_contains_invoice_renderer_and_review_sections(self) -> None:
        static = Path(__file__).resolve().parents[1] / "static"
        markup = (static / "index.html").read_text(encoding="utf-8")
        script = (static / "app.js").read_text(encoding="utf-8")

        self.assertIn('id="invoiceDraft"', markup)
        self.assertIn('id="invoiceEntries"', markup)
        self.assertIn('draft.object_type === "invoice"', script)
        self.assertIn("function renderInvoiceDraft", script)


if __name__ == "__main__":
    unittest.main()
