"""Check whether a building unit exists and has residents.

Process:
- extract building and unit hints from explicit inputs or the user query
- leave LLM extraction as a placeholder hook
- validate the building/unit against local building context
- return resident contact information in the payload when the unit is valid
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BUILDING_CONTEXT_PATH = (
    PROJECT_ROOT / "business_context" / "building_context" / "building_unit_resident.json"
)
PM_CONTEXT_PATH = PROJECT_ROOT / "business_context" / "user_context" / "pm_info.json"

UNIT_PREFIXES = ("unit", "apt", "apartment", "suite", "room", "#")


def load_json(path: str | Path) -> dict[str, Any]:
    """Load a JSON object from disk."""
    with Path(path).open("r", encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}.")
    return data


def normalize_unit_number(value: Any) -> str:
    """Normalize unit variants like ``Unit #1205`` to ``1205``."""
    if value is None:
        return ""

    text = str(value).strip()
    if not text:
        return ""

    normalized = text.lower()
    for prefix in UNIT_PREFIXES:
        normalized = normalized.replace(prefix, " ")

    return "".join(ch for ch in normalized if ch.isalnum()).upper()


def extract_unit_number(user_query: str | None) -> str:
    """Regex unit extraction. LLM fallback should be plugged in by the caller."""
    if not user_query:
        return ""

    patterns = [
        r"\b(?:unit|suite|apt|apartment|room)\s*(?:#|no\.?|number)?\s*([A-Za-z]?\d+[A-Za-z]?)\b",
        r"\#\s*([A-Za-z]?\d+[A-Za-z]?)\b",
        r"\b([A-Za-z]?\d+[A-Za-z]?)\s*(?:unit|suite|apt|apartment|room)\b",
    ]

    for pattern in patterns:
        match = re.search(pattern, user_query, flags=re.IGNORECASE)
        if match:
            return normalize_unit_number(match.group(1))

    return ""


def extract_unit_number_with_llm_placeholder(user_query: str | None) -> str:
    """Placeholder for LLM extraction.

    The checking process should not depend on an LLM. Replace this function with a
    real provider call later if regex extraction is insufficient.
    """
    _ = user_query
    return ""


def resolve_unit_number(
    unit_number: Any = None,
    user_query: str | None = None,
    use_llm_placeholder: bool = False,
) -> str:
    """Resolve the best unit candidate from explicit input, regex, then LLM hook."""
    explicit_unit = normalize_unit_number(unit_number)
    if explicit_unit:
        return explicit_unit

    regex_unit = extract_unit_number(user_query)
    if regex_unit:
        return regex_unit

    if use_llm_placeholder:
        return normalize_unit_number(extract_unit_number_with_llm_placeholder(user_query))

    return ""


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().casefold()


def get_property_manager(
    pm_data: dict[str, Any],
    property_manager_email: str | None = None,
    property_manager_name: str | None = None,
) -> dict[str, Any] | None:
    """Find a PM by email or name. Returns ``None`` when no PM filter is supplied."""
    email = normalize_text(property_manager_email)
    name = normalize_text(property_manager_name)

    if not email and not name:
        return None

    for manager in pm_data.get("property_managers", []):
        if not isinstance(manager, dict):
            continue
        if email and normalize_text(manager.get("email")) == email:
            return manager
        if name and normalize_text(manager.get("name")) == name:
            return manager

    return None


def permitted_building_ids(property_manager: dict[str, Any] | None) -> set[str] | None:
    """Return allowed building IDs, or ``None`` when permission filtering is unused."""
    if property_manager is None:
        return None

    building_ids = property_manager.get("building_ids", [])
    if not isinstance(building_ids, list):
        return set()

    return {str(building_id) for building_id in building_ids}


def iter_buildings(
    building_data: dict[str, Any],
    allowed_building_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Return buildings visible to the current check."""
    buildings = building_data.get("buildings", [])
    if not isinstance(buildings, list):
        return []

    visible_buildings = []
    for building in buildings:
        if not isinstance(building, dict):
            continue

        building_id = str(building.get("building_id", ""))
        if allowed_building_ids is not None and building_id not in allowed_building_ids:
            continue

        visible_buildings.append(building)

    return visible_buildings


def normalize_building_id(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().upper()


def building_matches_reference(building: dict[str, Any], reference: str) -> bool:
    target = normalize_text(reference)
    if not target:
        return False

    building_id = normalize_text(building.get("building_id"))
    building_name = normalize_text(building.get("name"))
    building_address = normalize_text(building.get("address"))
    return (
        target in {building_id, building_name}
        or target in building_address
        or bool(building_id and building_id in target)
        or bool(building_name and building_name in target)
    )


def resolve_building_id(
    building_data: dict[str, Any],
    building_id: Any = None,
    building_name: str | None = None,
    user_query: str | None = None,
    allowed_building_ids: set[str] | None = None,
) -> str:
    """Resolve a building ID from explicit values or known names in the query."""
    explicit_building_id = normalize_building_id(building_id)
    if explicit_building_id:
        return explicit_building_id

    visible_buildings = iter_buildings(building_data, allowed_building_ids)
    for reference in (building_name, user_query):
        if not reference:
            continue
        for building in visible_buildings:
            if building_matches_reference(building, reference):
                return normalize_building_id(building.get("building_id"))

    return ""


def find_building(
    building_data: dict[str, Any],
    building_id: str,
    allowed_building_ids: set[str] | None = None,
) -> dict[str, Any] | None:
    target_building_id = normalize_building_id(building_id)
    if not target_building_id:
        return None

    for building in iter_buildings(building_data, allowed_building_ids):
        if normalize_building_id(building.get("building_id")) == target_building_id:
            return building

    return None


def find_unit_in_building(
    building: dict[str, Any],
    unit_number: str,
) -> dict[str, Any] | None:
    target_unit = normalize_unit_number(unit_number)
    units = building.get("units", [])
    if not isinstance(units, list):
        return None

    for unit in units:
        if not isinstance(unit, dict):
            continue
        if normalize_unit_number(unit.get("unit_number")) == target_unit:
            return unit

    return None


def find_unit(
    building_data: dict[str, Any],
    unit_number: str,
    allowed_building_ids: set[str] | None = None,
    building_id: str | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Find a normalized unit in visible buildings."""
    target_building_id = normalize_building_id(building_id)

    if target_building_id:
        building = find_building(
            building_data,
            target_building_id,
            allowed_building_ids=allowed_building_ids,
        )
        if building is None:
            return None, None

        unit = find_unit_in_building(building, unit_number)
        if unit is not None:
            return building, unit
        return building, None

    for building in iter_buildings(building_data, allowed_building_ids):
        unit = find_unit_in_building(building, unit_number)
        if unit is not None:
            return building, unit

    return None, None


def resident_matches(
    resident: dict[str, Any],
    resident_name: str | None = None,
    resident_email: str | None = None,
) -> bool:
    """Check optional resident filters against a resident record."""
    name = normalize_text(resident_name)
    email = normalize_text(resident_email)

    if email and normalize_text(resident.get("email")) != email:
        return False

    if name and name not in normalize_text(resident.get("name")):
        return False

    return True


def filter_residents(
    residents: list[Any],
    resident_name: str | None = None,
    resident_email: str | None = None,
) -> list[dict[str, Any]]:
    """Return residents matching optional filters."""
    filtered = []
    for resident in residents:
        if isinstance(resident, dict) and resident_matches(
            resident,
            resident_name=resident_name,
            resident_email=resident_email,
        ):
            filtered.append(resident)
    return filtered


def make_response(payload: dict[str, Any]) -> dict[str, Any]:
    """Wrap payload in the Dify code-node output contract."""
    return {
        "unitResidents": payload,
        "unitFound": "true" if payload.get("found") else "false",
        "unitCheckMessage": str(payload.get("message", "")),
    }


def check_building_unit_resident(
    unit_number: Any = None,
    user_query: str | None = None,
    building_id: str | None = None,
    building_name: str | None = None,
    property_manager_email: str | None = None,
    property_manager_name: str | None = None,
    resident_name: str | None = None,
    resident_email: str | None = None,
    building_data: dict[str, Any] | None = None,
    pm_data: dict[str, Any] | None = None,
    use_llm_placeholder: bool = False,
) -> dict[str, Any]:
    """Validate a unit and return residents for that unit.

    If a property manager is provided, the check is limited to that PM's buildings.
    Resident name/email filters are optional and only used after the unit exists.
    """
    building_context = building_data or load_json(BUILDING_CONTEXT_PATH)
    pm_context = pm_data or load_json(PM_CONTEXT_PATH)
    property_manager = get_property_manager(
        pm_context,
        property_manager_email=property_manager_email,
        property_manager_name=property_manager_name,
    )

    if (property_manager_email or property_manager_name) and property_manager is None:
        return make_response(
            {
                "found": False,
                "reason": "property_manager_not_found",
                "unitNumber": normalize_unit_number(unit_number),
                "message": "Property manager was not found.",
            }
        )

    allowed_building_ids = permitted_building_ids(property_manager)
    resolved_building_id = resolve_building_id(
        building_context,
        building_id=building_id,
        building_name=building_name,
        user_query=user_query,
        allowed_building_ids=allowed_building_ids,
    )
    if (building_id or building_name) and not find_building(
        building_context,
        resolved_building_id,
        allowed_building_ids=allowed_building_ids,
    ):
        return make_response(
            {
                "found": False,
                "reason": "building_not_found",
                "unitNumber": normalize_unit_number(unit_number),
                "buildingId": resolved_building_id,
                "message": "Building was not found.",
            }
        )

    resolved_unit = resolve_unit_number(
        unit_number=unit_number,
        user_query=user_query,
        use_llm_placeholder=use_llm_placeholder,
    )

    if not resolved_unit:
        return make_response(
            {
                "found": False,
                "reason": "missing_unit_number",
                "unitNumber": "",
                "buildingId": resolved_building_id,
                "message": "Unit number is missing.",
            }
        )

    building, unit = find_unit(
        building_context,
        resolved_unit,
        allowed_building_ids=allowed_building_ids,
        building_id=resolved_building_id,
    )

    if building is not None and unit is None:
        return make_response(
            {
                "found": False,
                "reason": "unit_not_in_building",
                "unitNumber": resolved_unit,
                "buildingId": building.get("building_id"),
                "buildingName": building.get("name"),
                "message": f"Unit {resolved_unit} was not found in {building.get('name')}.",
            }
        )

    if unit is None or building is None:
        return make_response(
            {
                "found": False,
                "reason": "unit_not_found",
                "unitNumber": resolved_unit,
                "message": f"No residents were found for unit {resolved_unit}.",
            }
        )

    residents = unit.get("residents", [])
    if not isinstance(residents, list):
        residents = []

    matching_residents = filter_residents(
        residents,
        resident_name=resident_name,
        resident_email=resident_email,
    )

    if not residents:
        return make_response(
            {
                "found": False,
                "reason": "no_residents",
                "unitNumber": resolved_unit,
                "buildingId": building.get("building_id"),
                "buildingName": building.get("name"),
                "unit": unit,
                "message": f"Unit {resolved_unit} exists, but no residents were found.",
            }
        )

    if not matching_residents:
        return make_response(
            {
                "found": False,
                "reason": "resident_not_found",
                "unitNumber": resolved_unit,
                "buildingId": building.get("building_id"),
                "buildingName": building.get("name"),
                "unit": unit,
                "message": f"Unit {resolved_unit} exists, but the requested resident was not found.",
            }
        )

    payload = {
        "found": True,
        "reason": "residents_found",
        "unitNumber": resolved_unit,
        "buildingId": building.get("building_id"),
        "buildingName": building.get("name"),
        "buildingAddress": building.get("address"),
        "unit": {
            "unitNumber": unit.get("unit_number"),
            "occupancyType": unit.get("occupancy_type"),
            "residents": matching_residents,
        },
        "message": f"Residents found for unit {resolved_unit}.",
    }
    return make_response(payload)


def main(
    unitNumber: Any = None,
    userQuery: str | None = None,
    buildingId: str | None = None,
    buildingName: str | None = None,
    propertyManagerEmail: str | None = None,
    propertyManagerName: str | None = None,
    residentName: str | None = None,
    residentEmail: str | None = None,
) -> dict[str, Any]:
    """Dify-compatible entrypoint."""
    return check_building_unit_resident(
        unit_number=unitNumber,
        user_query=userQuery,
        building_id=buildingId,
        building_name=buildingName,
        property_manager_email=propertyManagerEmail,
        property_manager_name=propertyManagerName,
        resident_name=residentName,
        resident_email=residentEmail,
    )


if __name__ == "__main__":
    print(json.dumps(main(userQuery="Kitchen sink is leaking in unit 101"), indent=2))
