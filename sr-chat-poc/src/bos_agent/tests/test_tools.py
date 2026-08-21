from __future__ import annotations

import json
import unittest

from langchain.messages import HumanMessage
from langchain.tools import ToolRuntime

from bos_agent.backend import PlaceholderBackend, SERVICE_REQUEST_REQUIREMENTS
from bos_agent.runtime import create_demo_context
from bos_agent.tools import create_service_request


class MutationToolBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = PlaceholderBackend()
        self.context = create_demo_context(
            self.backend,
            conversation_id="tool_test",
        )
        location = self.backend.resolve_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=["101"],
            location_kind="unit",
        )
        validation = self.backend.validate_proposal(
            self.context,
            collected_fields={
                "title": "Leaking kitchen sink",
                "requestDetails": "Water is leaking below the kitchen sink.",
                "type": "plumbing",
                "issueArea": "kitchen",
            },
            location_receipt=location["data"]["location_receipt"],
            requirements_version=SERVICE_REQUEST_REQUIREMENTS["version"],
        )
        saved = self.backend.upsert_proposal(
            self.context,
            proposal_id=None,
            expected_version=None,
            validation_receipt=validation["data"]["validation_receipt"],
            idempotency_key="tool-proposal",
        )
        self.proposal = saved["data"]["proposal"]
        self.confirmation = saved["data"]["_confirmation"]

    def _runtime(self, user_text: str) -> ToolRuntime:
        return ToolRuntime(
            state={
                "messages": [HumanMessage(content=user_text)],
                "pending_confirmation": self.confirmation,
            },
            context=self.context,
            config={},
            stream_writer=lambda _: None,
            tool_call_id="call_create",
            store=None,
            tools=[],
        )

    def test_create_tool_requires_confirmation_in_latest_user_turn(self) -> None:
        refused = create_service_request.func(
            proposal_id=self.proposal["object_id"],
            expected_proposal_version=self.proposal["version"],
            idempotency_key="tool-create",
            runtime=self._runtime("Create a leaking-sink service request"),
        )
        refused_payload = json.loads(refused.update["messages"][0].content)
        self.assertFalse(refused_payload["ok"])
        self.assertEqual(
            refused_payload["error"]["code"],
            "CONFIRMATION_REQUIRED",
        )

        confirmed = create_service_request.func(
            proposal_id=self.proposal["object_id"],
            expected_proposal_version=self.proposal["version"],
            idempotency_key="tool-create",
            runtime=self._runtime("Yes, create it"),
        )
        confirmed_payload = json.loads(confirmed.update["messages"][0].content)
        self.assertTrue(confirmed_payload["ok"])


if __name__ == "__main__":
    unittest.main()
