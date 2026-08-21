from __future__ import annotations

import unittest

from bos_agent.backend import PlaceholderBackend, SERVICE_REQUEST_REQUIREMENTS
from bos_agent.runtime import create_demo_context


class PlaceholderBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = PlaceholderBackend()
        self.context = create_demo_context(
            self.backend,
            conversation_id="test_conversation",
        )

    def test_resolves_common_area_without_unit(self) -> None:
        result = self.backend.resolve_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=[],
            location_kind="building",
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["building"]["id"], "BLDG-001")
        self.assertEqual(result["data"]["units"], [])

    def test_resolves_unit_and_rejects_wrong_building(self) -> None:
        found = self.backend.resolve_location(
            self.context,
            building_reference="Lakeview Residences",
            unit_numbers=["1205"],
            location_kind="unit",
        )
        missing = self.backend.resolve_location(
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
            "UNIT_NOT_FOUND_OR_INACCESSIBLE",
        )

    def test_validates_and_creates_confirmed_service_request(self) -> None:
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
        proposal = self.backend.upsert_proposal(
            self.context,
            proposal_id=None,
            expected_version=None,
            validation_receipt=validation["data"]["validation_receipt"],
            idempotency_key="proposal-test",
        )
        proposal_data = proposal["data"]["proposal"]
        created = self.backend.create_service_request(
            self.context,
            proposal_id=proposal_data["object_id"],
            expected_proposal_version=proposal_data["version"],
            confirmation=proposal["data"]["_confirmation"],
            idempotency_key="create-test",
        )

        self.assertTrue(validation["ok"])
        self.assertTrue(proposal["ok"])
        self.assertTrue(created["ok"])
        self.assertEqual(
            created["data"]["service_request"]["buildingId"],
            "BLDG-001",
        )
        self.assertEqual(created["data"]["service_request"]["status"], "draft")

    def test_validation_returns_actionable_missing_fields(self) -> None:
        location = self.backend.resolve_location(
            self.context,
            building_reference="Maple Heights",
            unit_numbers=[],
            location_kind="building",
        )
        result = self.backend.validate_proposal(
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

    def test_update_uses_optimistic_concurrency(self) -> None:
        object_id = "sr_01K2ABCDEF123456789"
        loaded = self.backend.read_service_request(self.context, object_id)
        conflict = self.backend.update_service_request(
            self.context,
            object_id=object_id,
            expected_version=loaded["data"]["version"] + 1,
            changes={"title": "Updated title"},
            location_receipt=None,
            idempotency_key="conflict-test",
        )

        self.assertFalse(conflict["ok"])
        self.assertEqual(conflict["error"]["code"], "VERSION_CONFLICT")


if __name__ == "__main__":
    unittest.main()
