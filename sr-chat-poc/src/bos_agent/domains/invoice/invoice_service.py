"""Invoice extraction, validation, UI draft rendering, and typed patch service."""

from __future__ import annotations

import copy
import threading
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from pydantic import ValidationError

from bos_agent.attachments import AttachmentNotFoundError, AttachmentStore
from bos_agent.backend import failure, success
from bos_agent.domains.invoice.invoice_extraction import (
    InvoiceExtractionService,
    InvoiceSource,
    UnavailableInvoiceExtractionService,
)
from bos_agent.domains.invoice.invoice_patch import InvoiceDraftPatch
from bos_agent.domains.invoice.invoice_schema import (
    INVOICE_REQUIREMENTS,
    ExtractedValidation,
    InvoiceEntry,
    InvoiceFields,
)
from bos_agent.schemas import AgentRuntimeContext
from bos_agent.ui_draft_api import (
    PlaceholderUIDraftAPI,
    UIDraftNotFoundError,
    UIDraftVersionConflictError,
)


HST_RATE = Decimal("0.13")
TOLERANCE = Decimal("0.02")
EXTRACTION_RECEIPT_TTL_SECONDS = 15 * 60


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _decimal(value: Any) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal("0")


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return value


def _issue(code: str, message: str, *, field: str | None = None) -> dict[str, Any]:
    value: dict[str, Any] = {"code": code, "message": message}
    if field:
        value["field"] = field
    return value


def build_invoice_review(
    fields: InvoiceFields,
    reported: ExtractedValidation | dict[str, Any],
) -> dict[str, Any]:
    """Run the code-derived Ontario HST checks and return UI-safe issues."""

    reported_values = (
        reported
        if isinstance(reported, ExtractedValidation)
        else ExtractedValidation.model_validate(reported)
    )
    issues: list[dict[str, Any]] = []
    if not fields.subject.strip():
        issues.append(_issue("SUBJECT_REQUIRED", "Invoice subject is missing.", field="subject"))
    if not fields.vendor.name.strip():
        issues.append(_issue("VENDOR_NAME_REQUIRED", "Vendor name is missing.", field="vendor.name"))
    if not fields.refNumber.strip():
        issues.append(_issue("REFERENCE_NUMBER_REQUIRED", "Invoice number is missing.", field="refNumber"))
    if not fields.entries:
        issues.append(_issue("ENTRIES_REQUIRED", "At least one invoice entry is required.", field="entries"))
    for entry in fields.entries:
        if not entry.name.strip():
            issues.append(
                _issue(
                    "ENTRY_NAME_REQUIRED",
                    "An invoice entry is missing its description.",
                    field=f"entries.{entry.entryId}.name",
                )
            )

    subtotal = sum(
        (
            entry.price * entry.quantity + entry.incrementalAdjustment
            for entry in fields.entries
        ),
        Decimal("0"),
    )
    discount_amount = _decimal(fields.discount.amount if fields.discount else None)
    taxable = subtotal - discount_amount
    computed_tax = (taxable * HST_RATE).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    computed_total = taxable + computed_tax
    reported_tax = _decimal(reported_values.hstTaxes)
    reported_total = _decimal(reported_values.totalAmount)
    tax_match = abs(computed_tax - reported_tax) <= TOLERANCE
    total_match = abs(computed_total - reported_total) <= TOLERANCE
    if not tax_match:
        issues.append(
            _issue(
                "HST_MISMATCH",
                "Computed Ontario HST does not match the amount reported on the invoice.",
                field="_validation.hstTaxes",
            )
        )
    if not total_match:
        issues.append(
            _issue(
                "TOTAL_MISMATCH",
                "Computed invoice total does not match the reported total.",
                field="_validation.totalAmount",
            )
        )

    return {
        "status": "needs_attention" if issues else "ready_for_review",
        "passed": not issues,
        "issues": issues,
        "reported": {
            "hstTaxes": _json_value(reported_values.hstTaxes),
            "totalAmount": _json_value(reported_values.totalAmount),
        },
        "computed": {
            "subtotal": _json_value(subtotal),
            "discountAmount": _json_value(discount_amount),
            "taxable": _json_value(taxable),
            "hstTaxes": _json_value(computed_tax),
            "totalAmount": _json_value(computed_total),
            "taxMatch": tax_match,
            "totalMatch": total_match,
        },
    }


class PlaceholderInvoiceService:
    """Workspace-scoped Invoice draft service with short-lived extraction receipts."""

    def __init__(
        self,
        *,
        ui_drafts: PlaceholderUIDraftAPI | None = None,
        attachments: AttachmentStore | None = None,
        extractor: InvoiceExtractionService | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.ui_drafts = ui_drafts or PlaceholderUIDraftAPI()
        self.attachments = attachments or AttachmentStore()
        self.extractor = extractor or UnavailableInvoiceExtractionService()
        self._extractions: dict[str, dict[str, Any]] = {}

    def get_invoice_requirements(self, operation: str) -> dict[str, Any]:
        if operation not in {"create_draft", "edit_draft"}:
            return failure(
                "UNSUPPORTED_OPERATION",
                f"The Invoice draft operation '{operation}' is unsupported.",
            )
        requirements = copy.deepcopy(INVOICE_REQUIREMENTS)
        requirements["operation"] = operation
        return success(requirements, "The Invoice draft requirements were loaded.")

    def extract_invoice_pdf(
        self,
        context: AgentRuntimeContext,
        *,
        attachment_id: str,
        requirements_version: str,
    ) -> dict[str, Any]:
        if not context.has_capability("invoice.create_draft"):
            return failure("NOT_AUTHORIZED", "This user cannot create an Invoice draft.")
        if requirements_version != INVOICE_REQUIREMENTS["version"]:
            return failure(
                "STALE_REQUIREMENTS_VERSION",
                "The Invoice draft requirements changed. Reload and try again.",
                suggested_action="retry",
            )
        try:
            stored = self.attachments.get(context, attachment_id)
        except AttachmentNotFoundError:
            return failure(
                "ATTACHMENT_NOT_FOUND_OR_INACCESSIBLE",
                "The selected PDF attachment could not be accessed.",
                suggested_action="ask_user",
            )
        if stored.descriptor.mime_type != "application/pdf":
            return failure(
                "UNSUPPORTED_ATTACHMENT_TYPE",
                "Invoice creation requires one PDF attachment.",
                suggested_action="ask_user",
                missing_fields=["pdf_attachment"],
            )
        source = InvoiceSource(
            attachment_id=stored.descriptor.attachment_id,
            file_name=stored.descriptor.file_name,
            mime_type=stored.descriptor.mime_type,
            sha256=stored.descriptor.sha256,
            data=stored.data,
        )
        try:
            extracted = self.extractor.extract(source)
            document = extracted.document
            fields = InvoiceFields.model_validate(
                document.model_dump(mode="python", exclude={"validation"})
            )
            # These identities are application-owned. The extraction schema keeps
            # their Product-shaped slots for compatibility, but model output never
            # establishes an authoritative vendor or attachment reference.
            fields.vendor.vendorProfileId = None
            fields.attachments = []
            fields.vendorAttachments = []
        except Exception:
            return failure(
                "INVOICE_PARSE_FAILED",
                "The PDF could not be converted into an Invoice draft.",
                suggested_action="ask_user",
            )

        review = build_invoice_review(fields, document.validation)
        receipt = f"inv_extract_{uuid.uuid4().hex}"
        record = {
            "actor_id": context.actor_id,
            "workspace_id": context.workspace_id,
            "conversation_id": context.conversation_id,
            "created_monotonic": time.monotonic(),
            "fields": _json_value(fields.model_dump(mode="python")),
            "review": review,
            "source": {
                "file_name": stored.descriptor.file_name,
                "attachment_ref": stored.descriptor.attachment_id,
                "content_digest": stored.descriptor.sha256,
                "parser": extracted.parse_method,
                "runtime_s": extracted.runtime_seconds,
            },
        }
        with self._lock:
            self._extractions[receipt] = record
        return success(
            {
                "extraction_receipt": receipt,
                "review_status": review["status"],
                "issue_codes": [issue["code"] for issue in review["issues"]],
                "source_file_name": stored.descriptor.file_name,
                "can_create_draft": True,
            },
            "The PDF was extracted and can be shown as an Invoice draft.",
        )

    def _extraction_record(
        self,
        context: AgentRuntimeContext,
        receipt: str,
    ) -> dict[str, Any] | None:
        with self._lock:
            record = self._extractions.get(receipt)
        if (
            record is None
            or record.get("actor_id") != context.actor_id
            or record.get("workspace_id") != context.workspace_id
            or record.get("conversation_id") != context.conversation_id
            or time.monotonic() - float(record.get("created_monotonic", 0))
            > EXTRACTION_RECEIPT_TTL_SECONDS
        ):
            return None
        return record

    def render_invoice_draft(
        self,
        context: AgentRuntimeContext,
        *,
        extraction_receipt: str,
        draft_id: str,
        version: int,
    ) -> dict[str, Any]:
        if not context.has_capability("invoice.create_draft"):
            return failure("NOT_AUTHORIZED", "This user cannot create an Invoice draft.")
        record = self._extraction_record(context, extraction_receipt)
        if record is None:
            return failure(
                "EXTRACTION_RECEIPT_EXPIRED",
                "The Invoice extraction expired or belongs to another context.",
                suggested_action="retry",
            )
        draft = {
            "object_id": draft_id,
            "object_type": "invoice",
            "lifecycle": "ui_draft",
            "version": version,
            "fields": copy.deepcopy(record["fields"]),
            "review": copy.deepcopy(record["review"]),
            "source": copy.deepcopy(record["source"]),
            "updated_at": _now(),
        }
        try:
            posted = self.ui_drafts.post_draft(
                context.workspace_id,
                draft,
                expected_version=None,
            )
        except UIDraftVersionConflictError:
            return failure(
                "DRAFT_VERSION_CONFLICT",
                "An Invoice draft with this identity already exists.",
                suggested_action="reload",
            )
        with self._lock:
            self._extractions.pop(extraction_receipt, None)
        return success({"draft": posted}, "The Invoice UI draft was prepared.")

    def get_ui_draft(
        self,
        context: AgentRuntimeContext,
        *,
        draft_id: str,
    ) -> dict[str, Any]:
        if not context.has_capability("invoice.edit_draft"):
            return failure(
                "DRAFT_NOT_FOUND_OR_INACCESSIBLE",
                "The selected Invoice draft could not be accessed.",
            )
        try:
            draft = self.ui_drafts.get_draft(context.workspace_id, draft_id)
        except UIDraftNotFoundError:
            return failure(
                "DRAFT_NOT_FOUND_OR_INACCESSIBLE",
                "The selected Invoice draft could not be accessed.",
            )
        if (
            draft.get("object_type") != "invoice"
            or draft.get("lifecycle") not in {"ui_draft", "draft"}
        ):
            return failure(
                "DRAFT_NOT_FOUND_OR_INACCESSIBLE",
                "The selected Invoice draft could not be accessed.",
            )
        return success(
            {"draft": draft, "version": int(draft.get("version", 1))},
            "The current Invoice draft was loaded from the UI.",
        )

    @staticmethod
    def _apply_nested_updates(target: dict[str, Any], update: Any) -> None:
        values = update.model_dump(exclude_none=True, exclude={"clear_fields"})
        target.update(_json_value(values))
        for field_name in getattr(update, "clear_fields", []):
            target[field_name] = None

    def _apply_patch(
        self,
        current_fields: dict[str, Any],
        patch: InvoiceDraftPatch,
    ) -> InvoiceFields:
        fields = copy.deepcopy(current_fields)
        fields.update(_json_value(patch.set_fields.model_dump(exclude_none=True)))
        for field_name in patch.clear_fields:
            fields[field_name] = None

        if patch.vendor:
            vendor = fields.setdefault("vendor", {})
            vendor_values = patch.vendor.model_dump(
                exclude_none=True,
                exclude={"clear_fields", "contact", "contactInfo"},
            )
            vendor.update(_json_value(vendor_values))
            for field_name in patch.vendor.clear_fields:
                vendor[field_name] = None
            if patch.vendor.contact:
                self._apply_nested_updates(
                    vendor.setdefault("contact", {}), patch.vendor.contact
                )
            if patch.vendor.contactInfo:
                self._apply_nested_updates(
                    vendor.setdefault("contactInfo", {}), patch.vendor.contactInfo
                )

        if patch.expense_period:
            self._apply_nested_updates(
                fields.setdefault("expensePeriod", {}), patch.expense_period
            )
        if patch.memos:
            self._apply_nested_updates(fields.setdefault("memos", {}), patch.memos)
        if patch.clear_discount and patch.discount:
            raise ValueError("A discount cannot be set and cleared together.")
        if patch.clear_discount:
            fields["discount"] = None
        elif patch.discount:
            discount = fields.setdefault("discount", {}) or {}
            discount.update(_json_value(patch.discount.model_dump(exclude_none=True)))
            fields["discount"] = discount

        entries = list(fields.get("entries") or [])
        ids = [str(entry.get("entryId") or "") for entry in entries]
        if len(ids) != len(set(ids)):
            raise ValueError("Invoice entry identities are not unique.")
        remove_ids = list(patch.remove_entry_ids)
        update_ids = [entry.entry_id for entry in patch.update_entries]
        if len(remove_ids) != len(set(remove_ids)) or len(update_ids) != len(set(update_ids)):
            raise ValueError("An invoice entry cannot be patched more than once.")
        if set(remove_ids).intersection(update_ids):
            raise ValueError("An invoice entry cannot be updated and removed together.")
        known_ids = set(ids)
        if not set(remove_ids).issubset(known_ids) or not set(update_ids).issubset(known_ids):
            raise ValueError("An invoice entry patch referenced an unknown entry.")
        entries = [entry for entry in entries if entry.get("entryId") not in remove_ids]
        updates = {entry.entry_id: entry for entry in patch.update_entries}
        for entry in entries:
            update = updates.get(str(entry.get("entryId")))
            if update is None:
                continue
            entry.update(
                _json_value(
                    update.model_dump(
                        exclude_none=True,
                        exclude={"entry_id", "clear_memo"},
                    )
                )
            )
            if update.clear_memo:
                entry["memo"] = None
        for new_entry in patch.add_entries:
            entry = InvoiceEntry.model_validate(new_entry.model_dump(mode="python"))
            entries.append(_json_value(entry.model_dump(mode="python")))
        fields["entries"] = entries
        return InvoiceFields.model_validate(fields)

    def patch_ui_draft(
        self,
        context: AgentRuntimeContext,
        *,
        draft_id: str,
        patch: InvoiceDraftPatch,
    ) -> dict[str, Any]:
        if not context.has_capability("invoice.edit_draft"):
            return failure(
                "DRAFT_NOT_FOUND_OR_INACCESSIBLE",
                "The selected Invoice draft could not be accessed.",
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
            return failure("EMPTY_DRAFT_PATCH", "The draft patch has no changes.")
        if set(patch.set_fields.model_dump(exclude_none=True)).intersection(
            patch.clear_fields
        ):
            return failure(
                "CONFLICTING_DRAFT_PATCH",
                "A field cannot be set and cleared in the same patch.",
            )
        try:
            fields = self._apply_patch(current.get("fields", {}), patch)
        except (ValueError, ValidationError):
            return failure(
                "INVALID_DRAFT_PATCH",
                "The requested Invoice changes are invalid or incomplete.",
                suggested_action="ask_user",
            )

        reported = (current.get("review") or {}).get("reported") or {}
        candidate = copy.deepcopy(current)
        candidate["fields"] = _json_value(fields.model_dump(mode="python"))
        candidate["review"] = build_invoice_review(fields, reported)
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
            "The Invoice UI draft patch was applied.",
        )
