"""In-memory placeholder backend behind the agent tools.

Replace this module with BuildingOS API/repository adapters. The public tool
contracts should remain stable while this implementation is swapped out.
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
SERVICE_REQUEST_PATH = (
    PROJECT_ROOT
    / "business_context"
    / "modules"
    / "service_request"
    / "service_request_db.json"
)


# PLACEHOLDER: replace these fields and enums with the authoritative BuildingOS
# Service Request write contract.
SERVICE_REQUEST_REQUIREMENTS: dict[str, Any] = {
    "version": "placeholder-v1",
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


def _success(data: dict[str, Any], message: str) -> dict[str, Any]:
    return {
        "ok": True,
        "data": data,
        "error": None,
        "meta": {"request_id": f"req_{uuid.uuid4().hex[:12]}", "tool_version": "1"},
        "message": message,
    }


def _failure(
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
        "meta": {"request_id": f"req_{uuid.uuid4().hex[:12]}", "tool_version": "1"},
    }


class PlaceholderBackend:
    """Thread-safe local backend used by the initial implementation."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._buildings = self._load_json(BUILDINGS_PATH).get("buildings", [])
        service_request = self._load_json(SERVICE_REQUEST_PATH)
        self._service_requests: dict[str, dict[str, Any]] = {
            str(service_request.get("_id")): service_request
        }
        self._locations: dict[str, dict[str, Any]] = {}
        self._validations: dict[str, dict[str, Any]] = {}
        self._proposals: dict[str, dict[str, Any]] = {}
        self._proposal_scopes: dict[str, tuple[str, str]] = {}
        # The bundled example record belongs to the demo workspace. Replace this
        # metadata with authoritative tenancy checks in the production adapter.
        self._service_request_scopes: dict[str, str] = {
            object_id: "workspace_demo" for object_id in self._service_requests
        }
        self._idempotency: dict[tuple[str, ...], dict[str, Any]] = {}

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        with path.open("r", encoding="utf-8") as file:
            value = json.load(file)
        if not isinstance(value, dict):
            raise ValueError(f"Expected a JSON object in {path}.")
        return value

    @staticmethod
    def _normalize_unit(value: Any) -> str:
        return "".join(character for character in str(value or "") if character.isalnum()).upper()

    def get_requirements(self, operation: str) -> dict[str, Any]:
        if operation not in {
            "create_proposal",
            "edit_proposal",
            "create_service_request",
            "edit_service_request",
        }:
            return _failure(
                "UNSUPPORTED_OPERATION",
                f"The Service Request operation '{operation}' is not supported.",
            )
        requirements = copy.deepcopy(SERVICE_REQUEST_REQUIREMENTS)
        requirements["operation"] = operation
        if operation == "edit_service_request":
            requirements["required_fields"] = []
            requirements["patch_semantics"] = (
                "Only explicitly changed fields are required; omitted fields are preserved."
            )
        return _success(
            requirements,
            "The current placeholder Service Request requirements were loaded.",
        )

    def _visible_buildings(
        self, context: AgentRuntimeContext
    ) -> list[dict[str, Any]]:
        return [
            building
            for building in self._buildings
            if str(building.get("building_id")) in context.permitted_building_ids
        ]

    def resolve_location(
        self,
        context: AgentRuntimeContext,
        *,
        building_reference: str,
        unit_numbers: list[str],
        location_kind: str,
    ) -> dict[str, Any]:
        normalized_units = [
            self._normalize_unit(unit) for unit in unit_numbers if self._normalize_unit(unit)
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
            return _failure(
                "BUILDING_REQUIRED",
                "A building is required. Ask the user for the building name.",
                suggested_action="ask_user",
                missing_fields=["building_reference"],
            )

        if not candidates:
            return _failure(
                "UNIT_NOT_FOUND_OR_INACCESSIBLE",
                "The requested location could not be found in the buildings available to this user. Ask the user to verify it.",
                suggested_action="ask_user",
            )
        if len(candidates) > 1:
            safe_candidates = [
                {
                    "building_reference": building.get("building_id"),
                    "display_name": building.get("name"),
                    "address": building.get("address"),
                }
                for building in candidates
            ]
            return _failure(
                "AMBIGUOUS_LOCATION",
                "More than one accessible building matches. Ask the user to choose from the returned candidates.",
                suggested_action="ask_user",
                candidates=safe_candidates,
            )

        building = candidates[0]
        if location_kind == "unit" and len(normalized_units) != 1:
            return _failure(
                "UNIT_REQUIRED",
                "Exactly one unit number is required for an in-unit Service Request.",
                suggested_action="ask_user",
                missing_fields=["unit_numbers"],
            )
        if location_kind == "multiple_units" and len(normalized_units) < 2:
            return _failure(
                "UNIT_REQUIRED",
                "At least two unit numbers are required for a multi-unit Service Request.",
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
                return _failure(
                    "UNIT_NOT_FOUND_OR_INACCESSIBLE",
                    f"Unit {unit_number} could not be found in the selected building. Ask the user to verify it.",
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
        return _success(
            {
                "location_receipt": receipt,
                "building": location["building"],
                "units": location["units"],
                "warnings": warnings,
            },
            "The Service Request location was resolved.",
        )

    def validate_proposal(
        self,
        context: AgentRuntimeContext,
        *,
        collected_fields: dict[str, Any],
        location_receipt: str,
        requirements_version: str,
    ) -> dict[str, Any]:
        if requirements_version != SERVICE_REQUEST_REQUIREMENTS["version"]:
            return _failure(
                "STALE_REQUIREMENTS_VERSION",
                "The Service Request requirements changed. Reload them and validate again.",
                suggested_action="retry",
            )
        location = self._locations.get(location_receipt)
        if (
            location is None
            or location.get("actor_id") != context.actor_id
            or location.get("workspace_id") != context.workspace_id
        ):
            return _failure(
                "STALE_LOCATION_RECEIPT",
                "The resolved location is missing, expired, or no longer accessible. Resolve it again.",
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
            if definition["type"] == "string" and len(str(value)) < definition["min_length"]:
                invalid.append(field_name)
                continue
            canonical[field_name] = value

        if missing or invalid:
            return _failure(
                "MISSING_REQUIRED_FIELDS" if missing else "INVALID_FIELD_VALUE",
                "The proposal is incomplete or contains unsupported values. Ask the user for the fields listed in missing_fields.",
                suggested_action="ask_user",
                missing_fields=[*missing, *invalid],
            )

        canonical["location"] = {
            "kind": location["location_kind"],
            "building": location["building"],
            "units": location["units"],
        }
        receipt = f"val_{uuid.uuid4().hex}"
        validation = {
            "actor_id": context.actor_id,
            "workspace_id": context.workspace_id,
            "requirements_version": requirements_version,
            "canonical_fields": canonical,
            "location_receipt": location_receipt,
        }
        with self._lock:
            self._validations[receipt] = validation
        return _success(
            {
                "canonical_fields": canonical,
                "missing_fields": [],
                "warnings": [],
                "validation_receipt": receipt,
            },
            "The Service Request proposal is valid.",
        )

    def upsert_proposal(
        self,
        context: AgentRuntimeContext,
        *,
        proposal_id: str | None,
        expected_version: int | None,
        validation_receipt: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        operation = "edit_proposal" if proposal_id else "create_proposal"
        if not context.has_capability(operation):
            return _failure(
                "NOT_AUTHORIZED",
                "This user cannot perform that proposal operation in the current workspace.",
            )
        idempotency_slot = (
            context.actor_id,
            context.workspace_id,
            operation,
            idempotency_key,
        )
        with self._lock:
            if idempotency_slot in self._idempotency:
                return copy.deepcopy(self._idempotency[idempotency_slot])

            validation = self._validations.get(validation_receipt)
            if (
                validation is None
                or validation.get("actor_id") != context.actor_id
                or validation.get("workspace_id") != context.workspace_id
            ):
                return _failure(
                    "INVALID_VALIDATION_RECEIPT",
                    "The proposal validation is missing, expired, or belongs to another context. Validate again.",
                    suggested_action="retry",
                )

            if proposal_id:
                existing = self._proposals.get(proposal_id)
                if (
                    existing is None
                    or self._proposal_scopes.get(proposal_id)
                    != (context.actor_id, context.workspace_id)
                ):
                    return _failure(
                        "PROPOSAL_NO_LONGER_EDITABLE",
                        "The proposal is no longer available for editing.",
                    )
                if expected_version != existing["version"]:
                    return _failure(
                        "PROPOSAL_VERSION_CONFLICT",
                        "The proposal changed since it was read. Reload it before applying edits.",
                        suggested_action="reload",
                    )
                version = existing["version"] + 1
            else:
                proposal_id = f"proposal_{uuid.uuid4().hex[:12]}"
                version = 1

            proposal = {
                "object_id": proposal_id,
                "object_type": "service_request",
                "status": "ready_for_confirmation",
                "version": version,
                "fields": copy.deepcopy(validation["canonical_fields"]),
                "updated_at": _now(),
            }
            self._proposals[proposal_id] = proposal
            self._proposal_scopes[proposal_id] = (
                context.actor_id,
                context.workspace_id,
            )
            confirmation = {
                "token": f"confirm_{uuid.uuid4().hex}",
                "proposal_id": proposal_id,
                "proposal_version": version,
            }
            result = _success(
                {
                    "proposal": copy.deepcopy(proposal),
                    # The tool wrapper removes this before returning content to the model.
                    "_confirmation": confirmation,
                },
                "The reviewable Service Request proposal was saved.",
            )
            self._idempotency[idempotency_slot] = copy.deepcopy(result)
            return result

    def read_proposal(
        self, context: AgentRuntimeContext, proposal_id: str
    ) -> dict[str, Any]:
        if not context.has_capability("edit_proposal"):
            return _failure(
                "OBJECT_NOT_FOUND_OR_INACCESSIBLE",
                "The Service Request proposal could not be found or accessed.",
            )
        proposal = self._proposals.get(proposal_id)
        if (
            proposal is None
            or self._proposal_scopes.get(proposal_id)
            != (context.actor_id, context.workspace_id)
        ):
            return _failure(
                "OBJECT_NOT_FOUND_OR_INACCESSIBLE",
                "The Service Request proposal could not be found or accessed.",
            )
        building_id = str(
            proposal.get("fields", {}).get("location", {}).get("building", {}).get("id", "")
        )
        if building_id not in context.permitted_building_ids:
            return _failure(
                "OBJECT_NOT_FOUND_OR_INACCESSIBLE",
                "The Service Request proposal could not be found or accessed.",
            )
        return _success(
            {
                "proposal": copy.deepcopy(proposal),
                "version": proposal["version"],
                "allowed_actions": ["edit", "confirm"],
            },
            "The Service Request proposal was loaded.",
        )

    def create_service_request(
        self,
        context: AgentRuntimeContext,
        *,
        proposal_id: str,
        expected_proposal_version: int,
        confirmation: dict[str, Any] | None,
        idempotency_key: str,
    ) -> dict[str, Any]:
        if not context.has_capability("create_service_request"):
            return _failure(
                "NOT_AUTHORIZED",
                "This user cannot create a Service Request in the current workspace.",
            )
        idempotency_slot = (
            context.actor_id,
            context.workspace_id,
            "create_service_request",
            idempotency_key,
        )
        with self._lock:
            if idempotency_slot in self._idempotency:
                return copy.deepcopy(self._idempotency[idempotency_slot])
            proposal = self._proposals.get(proposal_id)
            if (
                proposal is None
                or self._proposal_scopes.get(proposal_id)
                != (context.actor_id, context.workspace_id)
                or proposal["version"] != expected_proposal_version
            ):
                return _failure(
                    "PROPOSAL_STALE",
                    "The proposal is missing or changed. Review the current proposal before confirming.",
                    suggested_action="reload",
                )
            if (
                not confirmation
                or confirmation.get("proposal_id") != proposal_id
                or confirmation.get("proposal_version") != expected_proposal_version
                or not confirmation.get("token")
            ):
                return _failure(
                    "CONFIRMATION_REQUIRED",
                    "Explicit confirmation for the current proposal version is required.",
                    suggested_action="ask_user",
                )

            object_id = f"sr_{uuid.uuid4().hex[:20]}"
            fields = copy.deepcopy(proposal["fields"])
            location = fields.pop("location")
            service_request = {
                "_id": object_id,
                "buildingId": location["building"]["id"],
                **fields,
                # PLACEHOLDER: production must derive real related identity IDs.
                "relatedIdentities": [
                    {
                        "identityType": "unit",
                        "identityId": unit["id"],
                        "displayName": unit["display_name"],
                    }
                    for unit in location["units"]
                ],
                "status": "draft",
                "createdDate": _now(),
                "updatedDate": _now(),
                "creatorId": context.actor_id,
                "version": 1,
            }
            self._service_requests[object_id] = service_request
            self._service_request_scopes[object_id] = context.workspace_id
            proposal["status"] = "stale"
            result = _success(
                {
                    "service_request": copy.deepcopy(service_request),
                    "applied_transition": "proposal_to_draft",
                },
                "A persisted Service Request draft was created.",
            )
            self._idempotency[idempotency_slot] = copy.deepcopy(result)
            return result

    def read_service_request(
        self, context: AgentRuntimeContext, object_id: str
    ) -> dict[str, Any]:
        if not context.has_capability("edit_service_request"):
            return _failure(
                "OBJECT_NOT_FOUND_OR_INACCESSIBLE",
                "The Service Request could not be found or accessed.",
            )
        record = self._service_requests.get(object_id)
        if (
            record is None
            or self._service_request_scopes.get(object_id) != context.workspace_id
            or str(record.get("buildingId")) not in context.permitted_building_ids
        ):
            return _failure(
                "OBJECT_NOT_FOUND_OR_INACCESSIBLE",
                "The Service Request could not be found or accessed.",
            )
        return _success(
            {
                "service_request": copy.deepcopy(record),
                "version": int(record.get("version", 1)),
                "allowed_actions": ["edit"],
            },
            "The Service Request was loaded.",
        )

    def update_service_request(
        self,
        context: AgentRuntimeContext,
        *,
        object_id: str,
        expected_version: int,
        changes: dict[str, Any],
        location_receipt: str | None,
        idempotency_key: str,
    ) -> dict[str, Any]:
        if not context.has_capability("edit_service_request"):
            return _failure("NOT_AUTHORIZED", "This user cannot edit Service Requests.")
        allowed = set(SERVICE_REQUEST_REQUIREMENTS["writable_fields"])
        if not changes or set(changes) - allowed:
            return _failure(
                "EMPTY_PATCH" if not changes else "INVALID_FIELD_VALUE",
                "No supported Service Request changes were supplied.",
                suggested_action="ask_user",
            )
        idempotency_slot = (
            context.actor_id,
            context.workspace_id,
            "edit_service_request",
            idempotency_key,
        )
        with self._lock:
            if idempotency_slot in self._idempotency:
                return copy.deepcopy(self._idempotency[idempotency_slot])
            record = self._service_requests.get(object_id)
            if (
                record is None
                or self._service_request_scopes.get(object_id) != context.workspace_id
                or str(record.get("buildingId")) not in context.permitted_building_ids
            ):
                return _failure(
                    "OBJECT_NOT_FOUND_OR_INACCESSIBLE",
                    "The Service Request could not be found or accessed.",
                )
            current_version = int(record.get("version", 1))
            if expected_version != current_version:
                return _failure(
                    "VERSION_CONFLICT",
                    "The Service Request changed since it was read. Reload it before editing.",
                    suggested_action="reload",
                )

            definitions = SERVICE_REQUEST_REQUIREMENTS["field_definitions"]
            for field_name, value in changes.items():
                definition = definitions[field_name]
                if value is None:
                    return _failure(
                        "INVALID_FIELD_VALUE",
                        f"Null cannot be used to remove '{field_name}'.",
                    )
                if definition["type"] == "enum" and value not in definition["values"]:
                    return _failure(
                        "INVALID_FIELD_VALUE",
                        f"The value for '{field_name}' is not allowed.",
                        suggested_action="ask_user",
                    )
                if (
                    definition["type"] == "string"
                    and len(str(value).strip()) < definition["min_length"]
                ):
                    return _failure(
                        "INVALID_FIELD_VALUE",
                        f"The value for '{field_name}' is too short.",
                        suggested_action="ask_user",
                    )

            if location_receipt:
                location = self._locations.get(location_receipt)
                if (
                    location is None
                    or location.get("actor_id") != context.actor_id
                    or location.get("workspace_id") != context.workspace_id
                ):
                    return _failure(
                        "STALE_LOCATION_RECEIPT",
                        "The new location must be resolved again.",
                        suggested_action="retry",
                    )
                record["buildingId"] = location["building"]["id"]
                record["relatedIdentities"] = [
                    {
                        "identityType": "unit",
                        "identityId": unit["id"],
                        "displayName": unit["display_name"],
                    }
                    for unit in location["units"]
                ]

            record.update(copy.deepcopy(changes))
            record["version"] = current_version + 1
            record["updatedDate"] = _now()
            result = _success(
                {
                    "service_request": copy.deepcopy(record),
                    "applied_changes": sorted(changes),
                    "version": record["version"],
                },
                "The Service Request was updated.",
            )
            self._idempotency[idempotency_slot] = copy.deepcopy(result)
            return result

    def proposal(self, proposal_id: str) -> dict[str, Any] | None:
        proposal = self._proposals.get(proposal_id)
        return copy.deepcopy(proposal) if proposal else None
