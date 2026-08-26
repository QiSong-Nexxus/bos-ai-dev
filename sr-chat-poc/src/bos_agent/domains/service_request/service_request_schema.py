"""LLM-authored fields for the Service Request draft domain."""

from typing import Any


# Platform-owned database fields are intentionally excluded. Building and unit
# identity are supplied by the user and resolved through the location tool.
SERVICE_REQUEST_REQUIREMENTS: dict[str, Any] = {
    "version": "bos-service-request-v3",
    "writable_fields": [
        "title",
        "shortTitle",
        "description",
        "category",
        "issueArea",
    ],
    "required_fields": ["title", "category", "issueArea"],
    "field_definitions": {
        "title": {"type": "string", "max_length": 200},
        "shortTitle": {"type": "string", "max_length": 100},
        "description": {"type": "string"},
        "category": {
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
        "required_scope": (
            "Every Service Request must resolve to at least one user-provided unit, "
            "either directly or through a user-provided predefined group. A common-"
            "area issue is not an exception. If neither is supplied, ask for a unit "
            "number."
        ),
        "unit": (
            "The user must provide exactly one unit. The building may be inferred "
            "from that unit, but the user must confirm it before validation."
        ),
        "multiple_units": (
            "The user must provide at least two units. The building may be inferred "
            "only when all units resolve to one building, and the user must confirm it."
        ),
        "groups": (
            "The user must provide a building and at least one predefined group. "
            "Group membership must come from the authoritative group lookup."
        ),
    },
}
