from __future__ import annotations

import json
import unittest
from dataclasses import replace

from langchain.messages import HumanMessage
from langchain.tools import ToolRuntime

from bos_agent.domains import DEFAULT_DOMAIN_REGISTRY, create_placeholder_backend
from bos_agent.domains.service_request import (
    ResidentReference,
    ResidentSelectionPatch,
    SERVICE_REQUEST_REQUIREMENTS,
    ServiceRequestDraftPatch,
    ServiceRequestFieldUpdates,
    confirm_service_request_building,
    create_service_request_draft,
    get_service_request_location_groups,
    patch_current_service_request_draft,
    read_current_service_request_draft,
    resolve_service_request_location,
)
from bos_agent.runtime import create_demo_context


class DraftToolBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = create_placeholder_backend()
        self.service = self.backend.service("service_request")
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
                "description": "Water is leaking below the kitchen sink.",
                "category": "plumbing",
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

    def _selected_context(self, draft: dict) -> object:
        return replace(
            self.context,
            selected_object_id=draft["object_id"],
            visible_objects=(
                {
                    "object_id": draft["object_id"],
                    "object_type": "service_request",
                    "lifecycle": "ui_draft",
                    "version": draft["version"],
                },
            ),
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
        self.assertNotIn("draft", command.update["active_task"]["artifact"])
        self.assertFalse(hasattr(self.backend, "create_service_request"))
        self.assertFalse(hasattr(self.service, "create_service_request"))

    def test_location_references_must_come_from_user_messages(self) -> None:
        missing_building = resolve_service_request_location.func(
            location_kind="unit",
            building_reference="Maple Heights",
            unit_numbers=["101"],
            runtime=self._runtime("Create a request for unit 101"),
        )
        missing_unit = resolve_service_request_location.func(
            location_kind="unit",
            building_reference="Maple Heights",
            unit_numbers=["101"],
            runtime=self._runtime("Create a request at Maple Heights"),
        )
        resolved = resolve_service_request_location.func(
            location_kind="unit",
            building_reference="Maple Heights",
            unit_numbers=["101"],
            runtime=self._runtime(
                "Create a request at Maple Heights for unit 101"
            ),
        )

        self.assertEqual(
            missing_building["error"]["code"],
            "BUILDING_NOT_USER_PROVIDED",
        )
        self.assertEqual(
            missing_unit["error"]["code"],
            "UNIT_NOT_USER_PROVIDED",
        )
        self.assertTrue(resolved["ok"])

    def test_user_building_name_allows_internal_canonical_id(self) -> None:
        resolved = resolve_service_request_location.func(
            location_kind="unit",
            building_reference="BLDG-002",
            unit_numbers=["304"],
            runtime=self._runtime(
                "Unit 304 is at Lakeview Residences"
            ),
        )
        resolved_from_fragment = resolve_service_request_location.func(
            location_kind="unit",
            building_reference="BLDG-002",
            unit_numbers=["304"],
            runtime=self._runtime("The building is Lakeview; use unit 304"),
        )

        self.assertTrue(resolved["ok"])
        self.assertTrue(resolved_from_fragment["ok"])
        self.assertEqual(resolved["data"]["building"]["id"], "BLDG-002")

    def test_group_membership_comes_from_service_lookup(self) -> None:
        runtime = self._runtime(
            "Create a request for the Ground Floor group at Maple Heights"
        )
        listed = get_service_request_location_groups.func(
            building_reference="Maple Heights",
            runtime=runtime,
        )
        resolved = resolve_service_request_location.func(
            location_kind="groups",
            building_reference="Maple Heights",
            group_references=["Ground Floor"],
            runtime=runtime,
        )

        self.assertEqual(listed["data"]["groups"][0]["unit_count"], 2)
        self.assertTrue(resolved["ok"])
        self.assertCountEqual(
            [unit["number"] for unit in resolved["data"]["units"]],
            ["101", "102"],
        )

    def test_common_area_without_unit_or_group_requests_unit_number(self) -> None:
        result = resolve_service_request_location.func(
            location_kind="groups",
            building_reference="Lakeview Residences",
            group_references=[],
            runtime=self._runtime(
                "Create a Service Request for a broken lobby light at "
                "Lakeview Residences"
            ),
        )

        self.assertEqual(result["error"]["code"], "UNIT_REQUIRED")
        self.assertEqual(result["error"]["missing_fields"], ["unit_numbers"])
        self.assertIn("Ask the user for a unit number", result["error"]["message"])

    def test_agent_cannot_use_inferred_building_before_user_confirmation(self) -> None:
        inferred = resolve_service_request_location.func(
            location_kind="unit",
            building_reference="",
            unit_numbers=["101"],
            runtime=self._runtime("Create a request for unit 101"),
        )
        receipt = inferred["data"]["building_confirmation_receipt"]
        unconfirmed = confirm_service_request_building.func(
            building_confirmation_receipt=receipt,
            runtime=self._runtime("Continue"),
        )
        confirmed = confirm_service_request_building.func(
            building_confirmation_receipt=receipt,
            runtime=self._runtime("Yes"),
        )

        self.assertTrue(inferred["data"]["requires_user_confirmation"])
        self.assertNotIn("location_receipt", inferred["data"])
        self.assertEqual(
            unconfirmed["error"]["code"],
            "BUILDING_CONFIRMATION_REQUIRED",
        )
        self.assertTrue(confirmed["ok"])
        self.assertIn("location_receipt", confirmed["data"])

    def test_patch_updates_only_requested_fields_and_checks_version(self) -> None:
        created = create_service_request_draft.func(
            validation_receipt=self._validation(title="Leaking kitchen sink"),
            runtime=self._runtime("Create the draft"),
        )
        active_task = created.update["active_task"]
        draft = self.service.ui_drafts.get_draft(
            self.context.workspace_id,
            active_task["artifact"]["draft_id"],
        )
        runtime = self._runtime(
            "Change the title to Urgent kitchen leak",
            active_task=active_task,
            active_task_revision=created.update["active_task_revision"],
        )
        updated = patch_current_service_request_draft.func(
            patch=ServiceRequestDraftPatch(
                expected_version=1,
                set_fields=ServiceRequestFieldUpdates(
                    title="Urgent kitchen leak"
                ),
            ),
            runtime=runtime,
        )
        updated_draft = updated.update["ui_events"][0]["draft"]
        payload = json.loads(updated.update["messages"][0].content)

        self.assertEqual(updated_draft["version"], 2)
        self.assertEqual(updated_draft["fields"]["title"], "Urgent kitchen leak")
        self.assertEqual(
            updated_draft["fields"]["description"],
            draft["fields"]["description"],
        )
        self.assertNotIn("draft", payload["data"])
        self.assertEqual(payload["data"]["applied_changes"], ["title"])

        conflict = patch_current_service_request_draft.func(
            patch=ServiceRequestDraftPatch(
                expected_version=1,
                set_fields=ServiceRequestFieldUpdates(title="Another title"),
            ),
            runtime=runtime,
        )
        conflict_payload = json.loads(conflict.update["messages"][0].content)
        self.assertEqual(
            conflict_payload["error"]["code"],
            "DRAFT_VERSION_CONFLICT",
        )

    def test_follow_up_patches_use_latest_agent_generated_draft(self) -> None:
        created = create_service_request_draft.func(
            validation_receipt=self._validation(title="Original title"),
            runtime=self._runtime("Create the draft"),
        )
        active_task = created.update["active_task"]
        draft_id = active_task["artifact"]["draft_id"]
        first_patch = patch_current_service_request_draft.func(
            patch=ServiceRequestDraftPatch(
                expected_version=1,
                set_fields=ServiceRequestFieldUpdates(
                    title="Title edited by the agent"
                ),
            ),
            runtime=self._runtime(
                "Change the title",
                active_task=active_task,
                active_task_revision=created.update["active_task_revision"],
            ),
        )
        updated = patch_current_service_request_draft.func(
            patch=ServiceRequestDraftPatch(
                expected_version=2,
                set_fields=ServiceRequestFieldUpdates(
                    description="Updated by the agent"
                ),
            ),
            runtime=self._runtime(
                "Change the description",
                active_task=first_patch.update["active_task"],
                active_task_revision=first_patch.update["active_task_revision"],
            ),
        )
        updated_draft = updated.update["ui_events"][0]["draft"]

        self.assertEqual(updated_draft["version"], 3)
        self.assertEqual(
            updated_draft["fields"]["title"],
            "Title edited by the agent",
        )
        self.assertEqual(
            updated_draft["fields"]["description"],
            "Updated by the agent",
        )

    def test_resident_name_authorizes_matching_canonical_id(self) -> None:
        location = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=["205"],
            location_kind="unit",
        )
        validation = self.service.validate_service_request_draft(
            self.context,
            collected_fields={
                "title": "Blocked drain",
                "category": "plumbing",
                "issueArea": "bathroom",
            },
            location_receipt=location["data"]["location_receipt"],
            requirements_version=SERVICE_REQUEST_REQUIREMENTS["version"],
        )
        created = create_service_request_draft.func(
            validation_receipt=validation["data"]["validation_receipt"],
            runtime=self._runtime("Create a draft for unit 205"),
        )
        draft = self.service.ui_drafts.get_draft(
            self.context.workspace_id,
            created.update["active_task"]["artifact"]["draft_id"]
        )
        runtime = self._runtime(
            "Only include Jessica Brown",
            active_task=created.update["active_task"],
            active_task_revision=created.update["active_task_revision"],
        )

        read = read_current_service_request_draft.func(runtime=runtime)
        patched = patch_current_service_request_draft.func(
            patch=ServiceRequestDraftPatch(
                expected_version=1,
                resident_selection=ResidentSelectionPatch(
                    mode="include_only",
                    references=[
                        ResidentReference(
                            reference="resident:jessica.brown@example.com"
                        )
                    ],
                ),
            ),
            runtime=runtime,
        )
        residents = patched.update["ui_events"][0]["draft"]["fields"][
            "location"
        ]["units"][0]["residents"]

        self.assertEqual(read["data"]["draft"]["version"], 1)
        self.assertEqual(
            [resident["name"] for resident in residents],
            ["Jessica Brown"],
        )

        unauthorized = patch_current_service_request_draft.func(
            patch=ServiceRequestDraftPatch(
                expected_version=2,
                resident_selection=ResidentSelectionPatch(
                    mode="include_only",
                    references=[
                        ResidentReference(
                            reference="resident:michael.brown@example.com"
                        )
                    ],
                ),
            ),
            runtime=self._runtime(
                "Only include Jessica Brown",
                active_task=patched.update["active_task"],
                active_task_revision=patched.update["active_task_revision"],
            ),
        )
        unauthorized_payload = json.loads(
            unauthorized.update["messages"][0].content
        )
        self.assertEqual(
            unauthorized_payload["error"]["code"],
            "RESIDENT_NOT_USER_PROVIDED",
        )

    def test_rejects_ui_seeded_draft_without_active_ai_task(self) -> None:
        created = create_service_request_draft.func(
            validation_receipt=self._validation(title="UI-owned draft"),
            runtime=self._runtime("Create the initial draft"),
        )
        created_id = created.update["active_task"]["artifact"]["draft_id"]
        seeded = self.service.ui_drafts.get_draft(
            self.context.workspace_id,
            created_id,
        )
        seeded["object_id"] = "draft_sr_from_ui"
        seeded["version"] = 7
        self.service.ui_drafts.seed_draft(self.context.workspace_id, seeded)
        context = self._selected_context(seeded)

        result = read_current_service_request_draft.func(
            runtime=self._runtime("Change this draft", context=context)
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "NO_ACTIVE_AI_DRAFT")

    def test_registered_tools_contain_no_save_or_publish_mutation(self) -> None:
        names = {tool.name for tool in DEFAULT_DOMAIN_REGISTRY.tools}

        self.assertNotIn("create_service_request", names)
        self.assertNotIn("update_service_request", names)
        self.assertNotIn("update_service_request_draft", names)
        self.assertIn("patch_current_service_request_draft", names)
        self.assertFalse(any("publish" in name or "save" in name for name in names))


if __name__ == "__main__":
    unittest.main()
