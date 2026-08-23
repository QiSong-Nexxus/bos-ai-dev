from __future__ import annotations

import copy
import json
import unittest
from dataclasses import replace

from langchain.messages import HumanMessage
from langchain.tools import ToolRuntime

from bos_agent.backend import PlaceholderBackend, SERVICE_REQUEST_REQUIREMENTS
from bos_agent.domains import DEFAULT_DOMAIN_REGISTRY
from bos_agent.domains.service_request import (
    create_service_request_draft,
    update_service_request_draft,
)
from bos_agent.runtime import create_demo_context


class DraftToolBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = PlaceholderBackend()
        self.service = self.backend.service_requests
        self.context = create_demo_context(
            self.backend,
            conversation_id="tool_test",
        )
        location = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=["101"],
            location_kind="unit",
        )
        self.location_receipt = location["data"]["location_receipt"]

    def _validation(self, *, title: str) -> str:
        result = self.service.validate_service_request_draft(
            self.context,
            collected_fields={
                "title": title,
                "requestDetails": "Water is leaking below the kitchen sink.",
                "type": "plumbing",
                "issueArea": "kitchen",
            },
            location_receipt=self.location_receipt,
            requirements_version=SERVICE_REQUEST_REQUIREMENTS["version"],
        )
        return result["data"]["validation_receipt"]

    def _runtime(self, user_text: str, *, context=None, **state) -> ToolRuntime:
        return ToolRuntime(
            state={"messages": [HumanMessage(content=user_text)], **state},
            context=context or self.context,
            config={},
            stream_writer=lambda _: None,
            tool_call_id="call_draft",
            store=None,
            tools=[],
        )

    def test_create_returns_ui_draft_and_never_persists_service_request(self) -> None:
        command = create_service_request_draft.func(
            validation_receipt=self._validation(title="Leaking kitchen sink"),
            runtime=self._runtime("Create a draft for the leaking sink"),
        )
        payload = json.loads(command.update["messages"][0].content)
        event = command.update["ui_events"][0]

        self.assertTrue(payload["ok"])
        self.assertEqual(event["type"], "upsert_draft")
        self.assertEqual(event["draft"]["lifecycle"], "ui_draft")
        self.assertEqual(command.update["active_task"]["status"], "ready_for_review")
        self.assertFalse(hasattr(self.backend, "create_service_request"))
        self.assertFalse(hasattr(self.service, "create_service_request"))

    def test_update_revises_exact_visible_draft_with_version_check(self) -> None:
        created = create_service_request_draft.func(
            validation_receipt=self._validation(title="Leaking kitchen sink"),
            runtime=self._runtime("Create the draft"),
        )
        active_task = created.update["active_task"]
        draft = active_task["artifact"]["draft"]
        runtime = self._runtime(
            "Change the title to Urgent kitchen leak",
            active_task=active_task,
            active_task_revision=created.update["active_task_revision"],
        )
        updated = update_service_request_draft.func(
            draft_id=draft["object_id"],
            expected_version=1,
            validation_receipt=self._validation(title="Urgent kitchen leak"),
            runtime=runtime,
        )
        updated_draft = updated.update["ui_events"][0]["draft"]

        self.assertEqual(updated_draft["version"], 2)
        self.assertEqual(updated_draft["fields"]["title"], "Urgent kitchen leak")

        conflict = update_service_request_draft.func(
            draft_id=draft["object_id"],
            expected_version=99,
            validation_receipt=self._validation(title="Another title"),
            runtime=runtime,
        )
        conflict_payload = json.loads(conflict.update["messages"][0].content)
        self.assertEqual(
            conflict_payload["error"]["code"],
            "DRAFT_VERSION_CONFLICT",
        )

    def test_visible_ui_draft_overrides_stale_checkpoint_copy(self) -> None:
        created = create_service_request_draft.func(
            validation_receipt=self._validation(title="Original title"),
            runtime=self._runtime("Create the draft"),
        )
        active_task = created.update["active_task"]
        visible_draft = copy.deepcopy(active_task["artifact"]["draft"])
        visible_draft["version"] = 4
        visible_draft["fields"]["title"] = "Title edited in UI"
        current_context = replace(
            self.context,
            visible_objects=(visible_draft,),
        )

        updated = update_service_request_draft.func(
            draft_id=visible_draft["object_id"],
            expected_version=4,
            validation_receipt=self._validation(title="Agent revision"),
            runtime=self._runtime(
                "Change the title to Agent revision",
                context=current_context,
                active_task=active_task,
                active_task_revision=created.update["active_task_revision"],
            ),
        )

        self.assertEqual(updated.update["ui_events"][0]["draft"]["version"], 5)

    def test_registered_tools_contain_no_save_or_publish_mutation(self) -> None:
        names = {tool.name for tool in DEFAULT_DOMAIN_REGISTRY.tools}

        self.assertNotIn("create_service_request", names)
        self.assertNotIn("update_service_request", names)
        self.assertFalse(any("publish" in name or "save" in name for name in names))


if __name__ == "__main__":
    unittest.main()
