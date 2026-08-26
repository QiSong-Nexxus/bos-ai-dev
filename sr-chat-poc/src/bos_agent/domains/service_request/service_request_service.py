"""Placeholder lookup and validation adapter for Service Request drafts."""

from __future__ import annotations

import copy
import json
import re
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bos_agent.backend import failure, success
from bos_agent.domains.service_request.service_request_patch import (
    ResidentSelectionPatch,
    ServiceRequestDraftPatch,
)
from bos_agent.domains.service_request.service_request_schema import (
    SERVICE_REQUEST_REQUIREMENTS,
)
from bos_agent.domains.service_request.ui_draft_api import (
    PlaceholderServiceRequestUIDraftAPI,
    UIDraftNotFoundError,
    UIDraftVersionConflictError,
)
from bos_agent.schemas import AgentRuntimeContext


PROJECT_ROOT = Path(__file__).resolve().parents[4]
BUILDINGS_PATH = (
    PROJECT_ROOT
    / "business_context"
    / "building_context"
    / "building_unit_resident.json"
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class PlaceholderServiceRequestService:
    """Thread-safe placeholder for Service Request lookup and validation APIs."""

    def __init__(
        self,
        ui_drafts: PlaceholderServiceRequestUIDraftAPI | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.ui_drafts = ui_drafts or PlaceholderServiceRequestUIDraftAPI()
        self._buildings = self._load_json(BUILDINGS_PATH).get("buildings", [])
        self._locations: dict[str, dict[str, Any]] = {}
        self._validations: dict[str, dict[str, Any]] = {}
        self._building_confirmations: dict[str, dict[str, Any]] = {}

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

    @staticmethod
    def _resident_details(unit: dict[str, Any]) -> list[dict[str, str]]:
        """Return resident data from the authoritative unit record."""

        default_role = str(unit.get("occupancy_type") or "")
        details = []
        for resident in unit.get("residents", []):
            if not isinstance(resident, dict):
                continue
            email = str(resident.get("email") or "")
            resident_id = str(
                resident.get("resident_id")
                or resident.get("id")
                or f"resident:{email.casefold()}"
            )
            details.append(
                {
                    "id": resident_id,
                    "name": str(resident.get("name") or ""),
                    "role": str(resident.get("role") or default_role),
                    "email": email,
                }
            )
        return details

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

    def _matching_buildings(
        self,
        context: AgentRuntimeContext,
        building_reference: str,
    ) -> list[dict[str, Any]]:
        reference = building_reference.strip().casefold()
        if not reference:
            return []
        matches = []
        for building in self._visible_buildings(context):
            building_id = str(building.get("building_id", ""))
            name = str(building.get("name", ""))
            address = str(building.get("address", ""))
            if (
                reference == building_id.casefold()
                or reference == name.casefold()
                or reference in name.casefold()
                or reference in address.casefold()
            ):
                matches.append(building)
        return matches

    def building_reference_was_provided(
        self,
        context: AgentRuntimeContext,
        *,
        building_reference: str,
        user_text: str,
    ) -> bool:
        """Accept a user-visible building name when tools use its canonical ID."""

        candidates = self._matching_buildings(context, building_reference)
        if len(candidates) != 1:
            return False
        building = candidates[0]
        normalized_text = " ".join(user_text.casefold().split())
        aliases = {
            " ".join(str(building.get(field) or "").casefold().split())
            for field in ("building_id", "name", "address")
        }
        if any(alias and alias in normalized_text for alias in aliases):
            return True

        # A distinctive name token such as "Lakeview" is a sufficient user-facing
        # reference when it identifies exactly one accessible building. Generic
        # words shared by multiple building names do not establish provenance.
        user_tokens = set(re.findall(r"[a-z0-9]+", normalized_text))
        target_tokens = {
            token
            for token in re.findall(
                r"[a-z0-9]+", str(building.get("name") or "").casefold()
            )
            if len(token) >= 4
        }
        other_tokens = {
            token
            for other in self._visible_buildings(context)
            if other is not building
            for token in re.findall(
                r"[a-z0-9]+", str(other.get("name") or "").casefold()
            )
            if len(token) >= 4
        }
        return bool(user_tokens.intersection(target_tokens - other_tokens))

    def list_service_location_groups(
        self,
        context: AgentRuntimeContext,
        *,
        building_reference: str,
    ) -> dict[str, Any]:
        """List group identity and size; membership remains service-owned."""

        candidates = self._matching_buildings(context, building_reference)
        if len(candidates) != 1:
            return failure(
                "LOCATION_NOT_FOUND_OR_INACCESSIBLE",
                "The building could not be uniquely resolved for group lookup.",
                suggested_action="ask_user",
            )
        building = candidates[0]
        groups = [
            {
                "id": group.get("group_id"),
                "display_name": group.get("name"),
                "unit_count": len(group.get("unit_numbers", [])),
            }
            for group in building.get("groups", [])
            if isinstance(group, dict)
        ]
        return success(
            {
                "building": {
                    "id": building.get("building_id"),
                    "display_name": building.get("name"),
                },
                "groups": groups,
            },
            "The predefined Service Request groups were loaded.",
        )

    def resolve_service_location(
        self,
        context: AgentRuntimeContext,
        *,
        building_reference: str,
        unit_numbers: list[str],
        group_references: list[str] | None = None,
        location_kind: str,
    ) -> dict[str, Any]:
        normalized_units = [
            normalized
            for value in unit_numbers
            if (normalized := self._normalize_unit(value))
        ]
        reference = building_reference.strip().casefold()
        normalized_group_references = [
            value.strip().casefold()
            for value in (group_references or [])
            if value.strip()
        ]

        if location_kind == "unit" and len(normalized_units) != 1:
            return failure(
                "UNIT_REQUIRED",
                "Exactly one user-provided unit number is required.",
                suggested_action="ask_user",
                missing_fields=["unit_numbers"],
            )
        if location_kind == "multiple_units" and len(normalized_units) < 2:
            return failure(
                "UNIT_REQUIRED",
                "At least two user-provided unit numbers are required.",
                suggested_action="ask_user",
                missing_fields=["unit_numbers"],
            )
        if location_kind == "groups" and not normalized_group_references:
            return failure(
                "UNIT_REQUIRED",
                (
                    "No predefined group was supplied. A user-provided unit number "
                    "is required, including for common-area issues."
                ),
                suggested_action="ask_user",
                missing_fields=["unit_numbers"],
            )
        if location_kind == "groups" and not reference:
            return failure(
                "BUILDING_REQUIRED",
                "A user-provided building is required for grouped locations.",
                suggested_action="ask_user",
                missing_fields=["building_reference"],
            )
        if location_kind == "groups" and normalized_units:
            return failure(
                "INVALID_LOCATION_INPUT",
                "Grouped locations accept group references, not model-supplied units.",
            )
        if location_kind not in {"unit", "multiple_units", "groups"}:
            return failure(
                "UNSUPPORTED_LOCATION_KIND",
                "Service Requests must be associated with one or more units.",
                suggested_action="ask_user",
                missing_fields=["unit_numbers"],
            )

        if reference:
            candidates = self._matching_buildings(context, building_reference)
        else:
            candidates = []
            for building in self._visible_buildings(context):
                available_units = {
                    self._normalize_unit(unit.get("unit_number"))
                    for unit in building.get("units", [])
                    if isinstance(unit, dict)
                }
                if all(unit in available_units for unit in normalized_units):
                    candidates.append(building)

        if not candidates:
            return failure(
                "LOCATION_NOT_FOUND_OR_INACCESSIBLE",
                (
                    "The location could not be found in the buildings available "
                    "to this user."
                ),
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
        if not reference:
            confirmation_receipt = f"bldg_confirm_{uuid.uuid4().hex}"
            with self._lock:
                self._building_confirmations[confirmation_receipt] = {
                    "actor_id": context.actor_id,
                    "workspace_id": context.workspace_id,
                    "building_id": building.get("building_id"),
                    "building_name": building.get("name"),
                    "unit_numbers": normalized_units,
                    "location_kind": location_kind,
                }
            return success(
                {
                    "requires_user_confirmation": True,
                    "building_confirmation_receipt": confirmation_receipt,
                    "proposed_building": {
                        "id": building.get("building_id"),
                        "display_name": building.get("name"),
                        "address": building.get("address"),
                    },
                    "unit_numbers": normalized_units,
                },
                "The building was inferred from the units and requires confirmation.",
            )

        resolved_groups: list[dict[str, Any]] = []
        if location_kind == "groups":
            available_groups = [
                group
                for group in building.get("groups", [])
                if isinstance(group, dict)
            ]
            for group_reference in normalized_group_references:
                matches = [
                    group
                    for group in available_groups
                    if group_reference
                    in {
                        str(group.get("group_id", "")).casefold(),
                        str(group.get("name", "")).casefold(),
                    }
                ]
                if len(matches) != 1:
                    return failure(
                        "GROUP_NOT_FOUND_OR_INACCESSIBLE",
                        "A predefined group could not be uniquely resolved.",
                        suggested_action="ask_user",
                    )
                if matches[0] not in resolved_groups:
                    resolved_groups.append(matches[0])
            normalized_units = list(
                dict.fromkeys(
                    self._normalize_unit(unit_number)
                    for group in resolved_groups
                    for unit_number in group.get("unit_numbers", [])
                    if self._normalize_unit(unit_number)
                )
            )
            if not normalized_units:
                return failure(
                    "EMPTY_GROUP",
                    "The selected predefined groups do not contain any units.",
                    suggested_action="ask_user",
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
                    "residents": self._resident_details(unit),
                }
                for unit in resolved_units
            ],
            "groups": [
                {
                    "id": group.get("group_id"),
                    "display_name": group.get("name"),
                }
                for group in resolved_groups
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
                "groups": location["groups"],
                "warnings": warnings,
            },
            "The Service Request location was resolved.",
        )

    def confirm_inferred_building(
        self,
        context: AgentRuntimeContext,
        *,
        building_confirmation_receipt: str,
        user_confirmation: str,
    ) -> dict[str, Any]:
        pending = self._building_confirmations.get(building_confirmation_receipt)
        if (
            pending is None
            or pending.get("actor_id") != context.actor_id
            or pending.get("workspace_id") != context.workspace_id
        ):
            return failure(
                "INVALID_BUILDING_CONFIRMATION_RECEIPT",
                "The building confirmation expired or belongs to another context.",
                suggested_action="retry",
            )

        normalized_confirmation = re.sub(
            r"[^a-z0-9]+", " ", user_confirmation.casefold()
        ).strip()
        affirmative_responses = {
            "yes",
            "yes please",
            "correct",
            "confirmed",
            "that is correct",
            "that s correct",
            "that is right",
            "that s right",
        }
        normalized_buildings = {
            re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
            for value in (
                str(pending.get("building_id", "")),
                str(pending.get("building_name", "")),
            )
            if value
        }
        building_was_named = normalized_confirmation in normalized_buildings
        if (
            normalized_confirmation not in affirmative_responses
            and not building_was_named
        ):
            return failure(
                "BUILDING_CONFIRMATION_REQUIRED",
                "Ask the user to explicitly confirm the inferred building.",
                suggested_action="ask_user",
            )

        result = self.resolve_service_location(
            context,
            building_reference=str(pending["building_id"]),
            unit_numbers=list(pending["unit_numbers"]),
            group_references=[],
            location_kind=str(pending["location_kind"]),
        )
        if result["ok"]:
            with self._lock:
                self._building_confirmations.pop(
                    building_confirmation_receipt, None
                )
        return result

    def get_ui_draft(
        self,
        context: AgentRuntimeContext,
        *,
        draft_id: str,
    ) -> dict[str, Any]:
        """Load one authoritative draft through the placeholder UI GET API."""

        try:
            draft = self.ui_drafts.get_draft(context.workspace_id, draft_id)
        except UIDraftNotFoundError:
            return failure(
                "DRAFT_NOT_FOUND_OR_INACCESSIBLE",
                "The selected Service Request draft could not be accessed.",
            )
        if (
            draft.get("object_type") != "service_request"
            or draft.get("lifecycle") not in {"ui_draft", "draft"}
        ):
            return failure(
                "DRAFT_NOT_FOUND_OR_INACCESSIBLE",
                "The selected Service Request draft could not be accessed.",
            )
        return success(
            {"draft": draft, "version": int(draft.get("version", 1))},
            "The current Service Request draft was loaded from the UI.",
        )

    def resident_references_were_provided(
        self,
        context: AgentRuntimeContext,
        *,
        draft_id: str,
        references: list[str],
        user_text: str,
    ) -> bool:
        """Authorize canonical resident aliases when the user named the resident."""

        if not references:
            return False
        read = self.get_ui_draft(context, draft_id=draft_id)
        if not read["ok"]:
            return False
        location = read["data"]["draft"].get("fields", {}).get("location", {})
        residents = [
            resident
            for unit in location.get("units", [])
            if isinstance(unit, dict)
            for resident in unit.get("residents", [])
            if isinstance(resident, dict)
        ]
        normalized_user_text = " ".join(user_text.casefold().split())
        for requested in references:
            reference = " ".join(requested.casefold().split())
            matches = []
            for resident in residents:
                aliases = {
                    " ".join(str(resident.get(field) or "").casefold().split())
                    for field in ("id", "name", "email")
                }
                if reference and reference in aliases:
                    matches.append(aliases)
            if len(matches) != 1:
                return False
            if not any(alias and alias in normalized_user_text for alias in matches[0]):
                return False
        return True

    @staticmethod
    def _validate_fields(
        collected_fields: dict[str, Any],
    ) -> tuple[dict[str, Any], list[str], list[str]]:
        canonical: dict[str, Any] = {}
        missing: list[str] = []
        invalid: list[str] = []
        definitions = SERVICE_REQUEST_REQUIREMENTS["field_definitions"]
        required_fields = set(SERVICE_REQUEST_REQUIREMENTS["required_fields"])
        for field_name in SERVICE_REQUEST_REQUIREMENTS["writable_fields"]:
            value = collected_fields.get(field_name)
            if value is None or (isinstance(value, str) and not value.strip()):
                if field_name in required_fields:
                    missing.append(field_name)
                continue
            definition = definitions[field_name]
            if definition["type"] in {"string", "enum"} and not isinstance(
                value, str
            ):
                invalid.append(field_name)
                continue
            value = value.strip()
            if (
                definition["type"] == "enum"
                and value not in definition["values"]
            ):
                invalid.append(field_name)
                continue
            max_length = definition.get("max_length")
            if max_length is not None and len(value) > max_length:
                invalid.append(field_name)
                continue
            canonical[field_name] = value
        return canonical, missing, invalid

    def _authoritative_location_residents(
        self,
        context: AgentRuntimeContext,
        location: dict[str, Any],
    ) -> dict[str, Any] | None:
        building_id = str((location.get("building") or {}).get("id") or "")
        building = next(
            (
                item
                for item in self._visible_buildings(context)
                if str(item.get("building_id")) == building_id
            ),
            None,
        )
        if building is None:
            return None
        units_by_number = {
            self._normalize_unit(unit.get("unit_number")): unit
            for unit in building.get("units", [])
            if isinstance(unit, dict)
        }
        authoritative = copy.deepcopy(location)
        for unit in authoritative.get("units", []):
            source = units_by_number.get(self._normalize_unit(unit.get("number")))
            if source is None:
                return None
            residents = self._resident_details(source)
            unit["residents"] = residents
            unit["resident_count"] = len(residents)
        return authoritative

    def _apply_resident_selection(
        self,
        context: AgentRuntimeContext,
        location: dict[str, Any],
        selection: ResidentSelectionPatch,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        authoritative = self._authoritative_location_residents(context, location)
        if authoritative is None:
            return None, failure(
                "LOCATION_NOT_FOUND_OR_INACCESSIBLE",
                "The draft location is no longer accessible.",
                suggested_action="reload",
            )
        if selection.mode == "include_all":
            if selection.references:
                return None, failure(
                    "INVALID_RESIDENT_SELECTION",
                    "include_all does not accept resident references.",
                )
            return authoritative, None
        if not selection.references:
            return None, failure(
                "RESIDENT_REQUIRED",
                "At least one resident reference is required.",
                suggested_action="ask_user",
                missing_fields=["resident_selection.references"],
            )

        residents = [
            (unit, resident)
            for unit in authoritative.get("units", [])
            for resident in unit.get("residents", [])
        ]
        selected_ids: set[str] = set()
        for requested in selection.references:
            reference = requested.reference.strip().casefold()
            matches = [
                (unit, resident)
                for unit, resident in residents
                if reference
                in {
                    str(resident.get("id", "")).casefold(),
                    str(resident.get("name", "")).casefold(),
                    str(resident.get("email", "")).casefold(),
                }
            ]
            if not matches:
                return None, failure(
                    "RESIDENT_NOT_FOUND_OR_INACCESSIBLE",
                    "A resident could not be found in the draft's resolved units.",
                    suggested_action="ask_user",
                )
            if len(matches) > 1:
                return None, failure(
                    "AMBIGUOUS_RESIDENT",
                    "More than one resident matches. Ask the user to choose.",
                    suggested_action="ask_user",
                    candidates=[
                        {
                            "resident_reference": resident.get("id"),
                            "display_name": resident.get("name"),
                            "email": resident.get("email"),
                            "unit_number": unit.get("number"),
                        }
                        for unit, resident in matches
                    ],
                )
            selected_ids.add(str(matches[0][1].get("id")))

        for unit in authoritative.get("units", []):
            unit["residents"] = [
                resident
                for resident in unit.get("residents", [])
                if str(resident.get("id")) in selected_ids
            ]
            unit["resident_count"] = len(unit["residents"])
        return authoritative, None

    def patch_ui_draft(
        self,
        context: AgentRuntimeContext,
        *,
        draft_id: str,
        patch: ServiceRequestDraftPatch,
    ) -> dict[str, Any]:
        """Apply a bounded patch to the latest authoritative UI draft."""

        if not context.has_capability("service_request.edit_draft"):
            return failure(
                "DRAFT_NOT_FOUND_OR_INACCESSIBLE",
                "The selected Service Request draft could not be accessed.",
            )
        read = self.get_ui_draft(context, draft_id=draft_id)
        if not read["ok"]:
            return read
        current = read["data"]["draft"]
        current_version = int(current.get("version", 1))
        if current_version != patch.expected_version:
            return failure(
                "DRAFT_VERSION_CONFLICT",
                "The UI draft changed. Reload it before applying the patch.",
                suggested_action="reload",
            )
        changed_sections = patch.changed_sections()
        if not changed_sections:
            return failure(
                "EMPTY_DRAFT_PATCH",
                "The draft patch does not contain any changes.",
            )
        set_fields = set(patch.set_fields.model_dump(exclude_none=True))
        conflicts = set_fields.intersection(patch.clear_fields)
        if conflicts:
            return failure(
                "CONFLICTING_DRAFT_PATCH",
                "A field cannot be set and cleared in the same patch.",
                missing_fields=sorted(conflicts),
            )

        candidate = copy.deepcopy(current)
        fields = candidate.setdefault("fields", {})
        for field_name, value in patch.set_fields.model_dump(
            exclude_none=True
        ).items():
            fields[field_name] = value
        for field_name in patch.clear_fields:
            fields.pop(field_name, None)

        if patch.location_receipt:
            location = self._locations.get(patch.location_receipt)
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
            fields["location"] = {
                "kind": location["location_kind"],
                "building": copy.deepcopy(location["building"]),
                "units": copy.deepcopy(location["units"]),
                "groups": copy.deepcopy(location["groups"]),
            }

        location = fields.get("location")
        if not isinstance(location, dict):
            return failure(
                "LOCATION_REQUIRED",
                "The Service Request draft requires a resolved location.",
                suggested_action="ask_user",
            )
        if patch.resident_selection:
            selected_location, selection_error = self._apply_resident_selection(
                context,
                location,
                patch.resident_selection,
            )
            if selection_error:
                return selection_error
            fields["location"] = selected_location

        canonical, missing, invalid = self._validate_fields(fields)
        if missing or invalid:
            return failure(
                "MISSING_REQUIRED_FIELDS" if missing else "INVALID_FIELD_VALUE",
                "The patched draft is incomplete or contains unsupported values.",
                suggested_action="ask_user",
                missing_fields=[*missing, *invalid],
            )
        canonical["location"] = copy.deepcopy(fields["location"])
        candidate["fields"] = canonical
        candidate["version"] = current_version + 1
        candidate["updated_at"] = _now()

        try:
            posted = self.ui_drafts.post_draft(
                context.workspace_id,
                candidate,
                expected_version=current_version,
            )
        except UIDraftVersionConflictError:
            return failure(
                "DRAFT_VERSION_CONFLICT",
                "The UI draft changed. Reload it before applying the patch.",
                suggested_action="reload",
            )
        return success(
            {
                "draft": posted,
                "previous_version": current_version,
                "applied_changes": changed_sections,
            },
            "The Service Request UI draft patch was applied.",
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

        canonical, missing, invalid = self._validate_fields(collected_fields)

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
            "groups": location["groups"],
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
        if operation != "create_draft":
            return failure(
                "UNSUPPORTED_OPERATION",
                "Existing UI drafts must be changed through a typed patch.",
            )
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
        try:
            draft = self.ui_drafts.post_draft(
                context.workspace_id,
                draft,
                expected_version=None,
            )
        except UIDraftVersionConflictError:
            return failure(
                "DRAFT_VERSION_CONFLICT",
                "A UI draft with this identity already exists.",
                suggested_action="reload",
            )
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
