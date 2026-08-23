"""Read-only fixtures and validation services used by the draft tools.

This placeholder never saves or publishes a BuildingOS product object. It keeps
short-lived resolution and validation receipts only so the tool boundary can be
tested locally. Replace it with authoritative APIs without changing the agent graph.
"""

from __future__ import annotations

import copy
import json
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bos_agent.schemas import AgentRuntimeContext


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BUILDINGS_PATH = (
    PROJECT_ROOT
    / "business_context"
    / "building_context"
    / "building_unit_resident.json"
)


# PLACEHOLDER: replace this with the authoritative Service Request draft schema.
SERVICE_REQUEST_REQUIREMENTS: dict[str, Any] = {
    "version": "placeholder-v2",
    "writable_fields": ["title", "requestDetails", "type", "issueArea"],
    "required_fields": ["title", "requestDetails", "type", "issueArea"],
    "field_definitions": {
        "title": {"type": "string", "min_length": 3},
        "requestDetails": {"type": "string", "min_length": 5},
        "type": {
            "type": "enum",
            "values": [
                "plumbing",
                "electrical",
                "hvac",
                "appliance",
                "structural",
                "cleaning",
                "pest_control",
                "general_maintenance",
                "other",
            ],
        },
        "issueArea": {
            "type": "enum",
            "values": [
                "kitchen",
                "bathroom",
                "living_room",
                "bedroom",
                "balcony",
                "ceiling",
                "roof",
                "basement",
                "hallway",
                "stairway",
                "parking",
                "storage",
                "lobby",
                "other",
            ],
        },
    },
    "location_rules": {
        "building": "A building is required; units are optional.",
        "unit": "A building and exactly one unit are required.",
        "multiple_units": "A building and at least two units are required.",
    },
}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def success(data: dict[str, Any], message: str) -> dict[str, Any]:
    return {
        "ok": True,
        "data": data,
        "error": None,
        "meta": {"request_id": f"req_{uuid.uuid4().hex[:12]}", "tool_version": "2"},
        "message": message,
    }


def failure(
    code: str,
    message: str,
    *,
    retryable: bool = False,
    suggested_action: str = "stop",
    missing_fields: list[str] | None = None,
    candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "ok": False,
        "data": None,
        "error": {
            "code": code,
            "message": message,
            "retryable": retryable,
            "suggested_action": suggested_action,
            "missing_fields": missing_fields or [],
            "candidates": candidates or [],
        },
        "meta": {"request_id": f"req_{uuid.uuid4().hex[:12]}", "tool_version": "2"},
    }


class PlaceholderServiceRequestService:
    """Thread-safe placeholder for Service Request lookup and validation APIs."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._buildings = self._load_json(BUILDINGS_PATH).get("buildings", [])
        self._locations: dict[str, dict[str, Any]] = {}
        self._validations: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        with path.open("r", encoding="utf-8") as file:
            value = json.load(file)
        if not isinstance(value, dict):
            raise ValueError(f"Expected a JSON object in {path}.")
        return value

    @staticmethod
    def _normalize_unit(value: Any) -> str:
        return "".join(
            character for character in str(value or "") if character.isalnum()
        ).upper()

    def get_service_request_requirements(self, operation: str) -> dict[str, Any]:
        if operation not in {"create_draft", "edit_draft"}:
            return failure(
                "UNSUPPORTED_OPERATION",
                f"The Service Request draft operation '{operation}' is unsupported.",
            )
        requirements = copy.deepcopy(SERVICE_REQUEST_REQUIREMENTS)
        requirements["operation"] = operation
        return success(
            requirements,
            "The current placeholder Service Request draft requirements were loaded.",
        )

    def _visible_buildings(
        self, context: AgentRuntimeContext
    ) -> list[dict[str, Any]]:
        return [
            building
            for building in self._buildings
            if str(building.get("building_id")) in context.permitted_building_ids
        ]

    def resolve_service_location(
        self,
        context: AgentRuntimeContext,
        *,
        building_reference: str,
        unit_numbers: list[str],
        location_kind: str,
    ) -> dict[str, Any]:
        normalized_units = [
            normalized
            for value in unit_numbers
            if (normalized := self._normalize_unit(value))
        ]
        visible = self._visible_buildings(context)
        reference = building_reference.strip().casefold()

        candidates: list[dict[str, Any]] = []
        if reference:
            for building in visible:
                building_id = str(building.get("building_id", ""))
                name = str(building.get("name", ""))
                address = str(building.get("address", ""))
                if (
                    reference == building_id.casefold()
                    or reference == name.casefold()
                    or reference in name.casefold()
                    or reference in address.casefold()
                ):
                    candidates.append(building)
        elif normalized_units:
            for building in visible:
                available = {
                    self._normalize_unit(unit.get("unit_number"))
                    for unit in building.get("units", [])
                    if isinstance(unit, dict)
                }
                if all(unit in available for unit in normalized_units):
                    candidates.append(building)
        else:
            return failure(
                "BUILDING_REQUIRED",
                "A building is required. Ask the user for the building name.",
                suggested_action="ask_user",
                missing_fields=["building_reference"],
            )

        if not candidates:
            return failure(
                "LOCATION_NOT_FOUND_OR_INACCESSIBLE",
                "The location could not be found in the buildings available to this user.",
                suggested_action="ask_user",
            )
        if len(candidates) > 1:
            return failure(
                "AMBIGUOUS_LOCATION",
                "More than one accessible building matches. Ask the user to choose.",
                suggested_action="ask_user",
                candidates=[
                    {
                        "building_reference": building.get("building_id"),
                        "display_name": building.get("name"),
                        "address": building.get("address"),
                    }
                    for building in candidates
                ],
            )

        building = candidates[0]
        if location_kind == "unit" and len(normalized_units) != 1:
            return failure(
                "UNIT_REQUIRED",
                "Exactly one unit number is required for an in-unit draft.",
                suggested_action="ask_user",
                missing_fields=["unit_numbers"],
            )
        if location_kind == "multiple_units" and len(normalized_units) < 2:
            return failure(
                "UNIT_REQUIRED",
                "At least two unit numbers are required for a multi-unit draft.",
                suggested_action="ask_user",
                missing_fields=["unit_numbers"],
            )

        units_by_number = {
            self._normalize_unit(unit.get("unit_number")): unit
            for unit in building.get("units", [])
            if isinstance(unit, dict)
        }
        resolved_units = []
        for unit_number in normalized_units:
            unit = units_by_number.get(unit_number)
            if unit is None:
                return failure(
                    "LOCATION_NOT_FOUND_OR_INACCESSIBLE",
                    f"Unit {unit_number} was not found in the selected building.",
                    suggested_action="ask_user",
                )
            resolved_units.append(unit)

        receipt = f"loc_{uuid.uuid4().hex}"
        location = {
            "actor_id": context.actor_id,
            "workspace_id": context.workspace_id,
            "location_kind": location_kind,
            "building": {
                "id": building.get("building_id"),
                "display_name": building.get("name"),
                "address": building.get("address"),
            },
            "units": [
                {
                    # PLACEHOLDER: the fixture has no stable unit ID.
                    "id": f"{building.get('building_id')}:{unit.get('unit_number')}",
                    "number": self._normalize_unit(unit.get("unit_number")),
                    "display_name": f"Unit {unit.get('unit_number')}",
                    "resident_count": len(unit.get("residents", [])),
                }
                for unit in resolved_units
            ],
        }
        with self._lock:
            self._locations[receipt] = location

        warnings = []
        if any(unit["resident_count"] == 0 for unit in location["units"]):
            warnings.append("One or more valid units have no active residents.")
        return success(
            {
                "location_receipt": receipt,
                "building": location["building"],
                "units": location["units"],
                "warnings": warnings,
            },
            "The Service Request location was resolved.",
        )

    def validate_service_request_draft(
        self,
        context: AgentRuntimeContext,
        *,
        collected_fields: dict[str, Any],
        location_receipt: str,
        requirements_version: str,
    ) -> dict[str, Any]:
        if requirements_version != SERVICE_REQUEST_REQUIREMENTS["version"]:
            return failure(
                "STALE_REQUIREMENTS_VERSION",
                "The draft requirements changed. Reload and validate again.",
                suggested_action="retry",
            )
        location = self._locations.get(location_receipt)
        if (
            location is None
            or location.get("actor_id") != context.actor_id
            or location.get("workspace_id") != context.workspace_id
        ):
            return failure(
                "STALE_LOCATION_RECEIPT",
                "The resolved location expired or is no longer accessible.",
                suggested_action="retry",
            )

        canonical: dict[str, Any] = {}
        missing: list[str] = []
        invalid: list[str] = []
        definitions = SERVICE_REQUEST_REQUIREMENTS["field_definitions"]
        for field_name in SERVICE_REQUEST_REQUIREMENTS["required_fields"]:
            value = collected_fields.get(field_name)
            if value is None or (isinstance(value, str) and not value.strip()):
                missing.append(field_name)
                continue
            if isinstance(value, str):
                value = value.strip()
            definition = definitions[field_name]
            if definition["type"] == "enum" and value not in definition["values"]:
                invalid.append(field_name)
                continue
            if (
                definition["type"] == "string"
                and len(str(value)) < definition["min_length"]
            ):
                invalid.append(field_name)
                continue
            canonical[field_name] = value

        if missing or invalid:
            return failure(
                "MISSING_REQUIRED_FIELDS" if missing else "INVALID_FIELD_VALUE",
                "The draft is incomplete or contains unsupported values.",
                suggested_action="ask_user",
                missing_fields=[*missing, *invalid],
            )

        canonical["location"] = {
            "kind": location["location_kind"],
            "building": location["building"],
            "units": location["units"],
        }
        receipt = f"val_{uuid.uuid4().hex}"
        with self._lock:
            self._validations[receipt] = {
                "actor_id": context.actor_id,
                "workspace_id": context.workspace_id,
                "canonical_fields": canonical,
                "location_receipt": location_receipt,
            }
        return success(
            {
                "canonical_fields": canonical,
                "missing_fields": [],
                "warnings": [],
                "validation_receipt": receipt,
            },
            "The Service Request draft is valid.",
        )

    def render_service_request_draft(
        self,
        context: AgentRuntimeContext,
        *,
        operation: str,
        validation_receipt: str,
        draft_id: str,
        version: int,
    ) -> dict[str, Any]:
        capability = f"service_request.{operation}"
        if not context.has_capability(capability):
            return failure(
                "NOT_AUTHORIZED",
                "This user cannot create or edit a Service Request draft.",
            )
        validation = self._validations.get(validation_receipt)
        if (
            validation is None
            or validation.get("actor_id") != context.actor_id
            or validation.get("workspace_id") != context.workspace_id
        ):
            return failure(
                "INVALID_VALIDATION_RECEIPT",
                "The draft validation expired or belongs to another context.",
                suggested_action="retry",
            )
        draft = {
            "object_id": draft_id,
            "object_type": "service_request",
            "lifecycle": "ui_draft",
            "version": version,
            "fields": copy.deepcopy(validation["canonical_fields"]),
            "updated_at": _now(),
        }
        return success(
            {
                "draft": draft,
                "resolved_refs": {
                    "location_receipt": validation["location_receipt"],
                    "building_id": draft["fields"]["location"]["building"]["id"],
                },
            },
            "The Service Request UI draft was prepared.",
        )


class PlaceholderBackend:
    """Dependency container; future domains receive their own service adapters."""

    def __init__(self) -> None:
        self.service_requests = PlaceholderServiceRequestService()
