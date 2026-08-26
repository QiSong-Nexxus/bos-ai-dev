"""Typed, bounded patch operations for Service Request UI drafts."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from bos_agent.schemas import StrictModel


class ServiceRequestFieldUpdates(StrictModel):
    title: str | None = None
    shortTitle: str | None = None
    description: str | None = None
    category: str | None = None
    issueArea: str | None = None


class ResidentReference(StrictModel):
    reference: str = Field(
        description=(
            "Prefer the exact resident name written by the user. A matching "
            "authoritative email or resident ID is accepted only when the user "
            "named that same resident."
        )
    )


class ResidentSelectionPatch(StrictModel):
    mode: Literal["include_only", "include_all"] = Field(
        description=(
            "Use include_only to keep named residents without removing their units; "
            "use include_all to restore all authoritative residents."
        )
    )
    references: list[ResidentReference] = Field(default_factory=list)


class ServiceRequestDraftPatch(StrictModel):
    expected_version: int = Field(ge=0)
    set_fields: ServiceRequestFieldUpdates = Field(
        default_factory=ServiceRequestFieldUpdates
    )
    clear_fields: list[Literal["shortTitle", "description"]] = Field(
        default_factory=list
    )
    location_receipt: str | None = None
    resident_selection: ResidentSelectionPatch | None = None

    def changed_sections(self) -> list[str]:
        sections = list(self.set_fields.model_dump(exclude_none=True))
        sections.extend(f"clear:{field}" for field in self.clear_fields)
        if self.location_receipt:
            sections.append("location")
        if self.resident_selection:
            sections.append("resident_selection")
        return sections
