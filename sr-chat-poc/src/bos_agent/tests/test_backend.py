from __future__ import annotations

import unittest

from bos_agent.backend import Backend
from bos_agent.domains import create_placeholder_backend
from bos_agent.domains.service_request import SERVICE_REQUEST_REQUIREMENTS
from bos_agent.runtime import create_demo_context


class BackendTests(unittest.TestCase):
    def test_resolves_services_by_domain_key(self) -> None:
        service = object()
        backend = Backend({"example": service})

        self.assertIs(backend.service("example"), service)
        with self.assertRaisesRegex(LookupError, "missing"):
            backend.service("missing")


class ServiceRequestServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = create_placeholder_backend()
        self.service = self.backend.service("service_request")
        self.context = create_demo_context(
            self.backend,
            conversation_id="test_conversation",
        )

    def test_rejects_location_without_unit(self) -> None:
        result = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=[],
            location_kind="unit",
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "UNIT_REQUIRED")

    def test_common_area_group_mode_without_group_requires_unit(self) -> None:
        result = self.service.resolve_service_location(
            self.context,
            building_reference="Lakeview Residences",
            unit_numbers=[],
            group_references=[],
            location_kind="groups",
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "UNIT_REQUIRED")
        self.assertEqual(result["error"]["missing_fields"], ["unit_numbers"])

    def test_inferred_building_requires_explicit_confirmation(self) -> None:
        inferred = self.service.resolve_service_location(
            self.context,
            building_reference="",
            unit_numbers=["101"],
            location_kind="unit",
        )
        receipt = inferred["data"]["building_confirmation_receipt"]
        unconfirmed = self.service.confirm_inferred_building(
            self.context,
            building_confirmation_receipt=receipt,
            user_confirmation="No, not Maple Heights",
        )
        confirmed = self.service.confirm_inferred_building(
            self.context,
            building_confirmation_receipt=receipt,
            user_confirmation="Yes",
        )

        self.assertTrue(inferred["ok"])
        self.assertTrue(inferred["data"]["requires_user_confirmation"])
        self.assertNotIn("location_receipt", inferred["data"])
        self.assertEqual(
            unconfirmed["error"]["code"],
            "BUILDING_CONFIRMATION_REQUIRED",
        )
        self.assertTrue(confirmed["ok"])
        self.assertEqual(confirmed["data"]["building"]["id"], "BLDG-001")

    def test_resolves_unit_and_rejects_wrong_building(self) -> None:
        found = self.service.resolve_service_location(
            self.context,
            building_reference="Lakeview Residences",
            unit_numbers=["1205"],
            location_kind="unit",
        )
        missing = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=["1205"],
            location_kind="unit",
        )

        self.assertTrue(found["ok"])
        self.assertEqual(found["data"]["units"][0]["number"], "1205")
        self.assertEqual(
            found["data"]["units"][0]["residents"],
            [
                {
                    "id": "resident:kevin.zhang@example.com",
                    "name": "Kevin Zhang",
                    "role": "tenant",
                    "email": "kevin.zhang@example.com",
                }
            ],
        )
        self.assertFalse(missing["ok"])
        self.assertEqual(
            missing["error"]["code"],
            "LOCATION_NOT_FOUND_OR_INACCESSIBLE",
        )

    def test_lists_and_resolves_predefined_group_membership(self) -> None:
        listed = self.service.list_service_location_groups(
            self.context,
            building_reference="Maple Heights",
        )
        resolved = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=[],
            group_references=["Ground Floor"],
            location_kind="groups",
        )

        self.assertTrue(listed["ok"])
        self.assertEqual(listed["data"]["groups"][0]["id"], "GRP-001")
        self.assertEqual(listed["data"]["groups"][0]["unit_count"], 2)
        self.assertTrue(resolved["ok"])
        self.assertEqual(resolved["data"]["groups"][0]["id"], "GRP-001")
        self.assertCountEqual(
            [unit["number"] for unit in resolved["data"]["units"]],
            ["101", "102"],
        )

    def test_validates_and_renders_ui_draft_without_product_mutation(self) -> None:
        location = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=["101"],
            location_kind="unit",
        )
        validation = self.service.validate_service_request_draft(
            self.context,
            collected_fields={
                "title": "Leaking kitchen sink",
                "shortTitle": "Sink leak",
                "description": "Water is leaking below the kitchen sink.",
                "category": "plumbing",
                "issueArea": "kitchen",
            },
            location_receipt=location["data"]["location_receipt"],
            requirements_version=SERVICE_REQUEST_REQUIREMENTS["version"],
        )
        rendered = self.service.render_service_request_draft(
            self.context,
            operation="create_draft",
            validation_receipt=validation["data"]["validation_receipt"],
            draft_id="draft_sr_test",
            version=1,
        )

        self.assertTrue(validation["ok"])
        self.assertTrue(rendered["ok"])
        self.assertEqual(
            rendered["data"]["draft"]["fields"]["location"]["building"]["id"],
            "BLDG-001",
        )
        self.assertEqual(rendered["data"]["draft"]["lifecycle"], "ui_draft")
        self.assertEqual(
            rendered["data"]["draft"]["fields"]["description"],
            "Water is leaking below the kitchen sink.",
        )
        self.assertEqual(
            rendered["data"]["draft"]["fields"]["location"]["units"][0][
                "residents"
            ][0],
            {
                "id": "resident:daniel.lee@example.com",
                "name": "Daniel Lee",
                "role": "tenant",
                "email": "daniel.lee@example.com",
            },
        )
        self.assertFalse(hasattr(self.backend, "create_service_request"))
        self.assertFalse(hasattr(self.service, "create_service_request"))

    def test_validation_returns_actionable_missing_fields(self) -> None:
        location = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=["101"],
            location_kind="unit",
        )
        result = self.service.validate_service_request_draft(
            self.context,
            collected_fields={"title": "Lobby leak"},
            location_receipt=location["data"]["location_receipt"],
            requirements_version=SERVICE_REQUEST_REQUIREMENTS["version"],
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "MISSING_REQUIRED_FIELDS")
        self.assertCountEqual(
            result["error"]["missing_fields"],
            ["category", "issueArea"],
        )

    def test_rejects_unsupported_category_and_issue_area(self) -> None:
        location = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=["101"],
            location_kind="unit",
        )
        result = self.service.validate_service_request_draft(
            self.context,
            collected_fields={
                "title": "Leaking kitchen sink",
                "category": "water_problem",
                "issueArea": "utility_closet",
            },
            location_receipt=location["data"]["location_receipt"],
            requirements_version=SERVICE_REQUEST_REQUIREMENTS["version"],
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "INVALID_FIELD_VALUE")
        self.assertCountEqual(
            result["error"]["missing_fields"],
            ["category", "issueArea"],
        )

    def test_rejects_values_longer_than_database_columns(self) -> None:
        location = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=["101"],
            location_kind="unit",
        )
        result = self.service.validate_service_request_draft(
            self.context,
            collected_fields={
                "title": "x" * 201,
                "category": "plumbing",
                "issueArea": "kitchen",
            },
            location_receipt=location["data"]["location_receipt"],
            requirements_version=SERVICE_REQUEST_REQUIREMENTS["version"],
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "INVALID_FIELD_VALUE")
        self.assertEqual(result["error"]["missing_fields"], ["title"])

    def test_requirements_expose_draft_operations_only(self) -> None:
        created = self.service.get_service_request_requirements("create_draft")
        edited = self.service.get_service_request_requirements("edit_draft")
        persisted = self.service.get_service_request_requirements(
            "create_service_request"
        )

        self.assertTrue(created["ok"])
        self.assertTrue(edited["ok"])
        self.assertFalse(persisted["ok"])
        self.assertCountEqual(
            created["data"]["required_fields"],
            ["title", "category", "issueArea"],
        )
        self.assertIn(
            "general_maintenance",
            created["data"]["field_definitions"]["category"]["values"],
        )
        self.assertIn(
            "living_room",
            created["data"]["field_definitions"]["issueArea"]["values"],
        )


if __name__ == "__main__":
    unittest.main()
