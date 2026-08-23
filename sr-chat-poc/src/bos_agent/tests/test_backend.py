from __future__ import annotations

import unittest

from bos_agent.backend import PlaceholderBackend, SERVICE_REQUEST_REQUIREMENTS
from bos_agent.runtime import create_demo_context


class PlaceholderBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = PlaceholderBackend()
        self.service = self.backend.service_requests
        self.context = create_demo_context(
            self.backend,
            conversation_id="test_conversation",
        )

    def test_resolves_common_area_without_unit(self) -> None:
        result = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=[],
            location_kind="building",
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["building"]["id"], "BLDG-001")
        self.assertEqual(result["data"]["units"], [])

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
        self.assertFalse(missing["ok"])
        self.assertEqual(
            missing["error"]["code"],
            "LOCATION_NOT_FOUND_OR_INACCESSIBLE",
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
                "requestDetails": "Water is leaking below the kitchen sink.",
                "type": "plumbing",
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
        self.assertFalse(hasattr(self.backend, "create_service_request"))
        self.assertFalse(hasattr(self.service, "create_service_request"))

    def test_validation_returns_actionable_missing_fields(self) -> None:
        location = self.service.resolve_service_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=[],
            location_kind="building",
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
            ["requestDetails", "type", "issueArea"],
        )

    def test_requirements_expose_draft_operations_only(self) -> None:
        created = self.service.get_service_request_requirements("create_draft")
        edited = self.service.get_service_request_requirements("edit_draft")
        persisted = self.service.get_service_request_requirements(
            "create_service_request"
        )

        self.assertTrue(created["ok"])
        self.assertTrue(edited["ok"])
        self.assertFalse(persisted["ok"])


if __name__ == "__main__":
    unittest.main()
