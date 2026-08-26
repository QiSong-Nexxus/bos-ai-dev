"""Strict code-derived schema for Invoice UI drafts."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class InvoiceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class VendorContact(InvoiceModel):
    name: str | None = None
    title: str | None = None
    email: str | None = None
    phone: str | None = None


class VendorContactInfo(InvoiceModel):
    street1: str | None = None
    city: str | None = None
    province: str | None = None
    postalCode: str | None = None
    country: str | None = None


class InvoiceVendor(InvoiceModel):
    vendorProfileId: str | None = None
    name: str
    contact: VendorContact = Field(default_factory=VendorContact)
    contactInfo: VendorContactInfo = Field(default_factory=VendorContactInfo)
    cra: str | None = None
    isRegistered: bool = False


class ExpensePeriod(InvoiceModel):
    type: Literal["ONE_TIME", "RECURRING"]
    fromDate: str | None = None
    toDate: str | None = None


class InvoiceEntry(InvoiceModel):
    entryId: str = Field(default_factory=lambda: f"line_{uuid.uuid4().hex[:12]}")
    name: str
    quantity: Decimal
    price: Decimal
    incrementalAdjustment: Decimal = Decimal("0")
    memo: str | None = None


class ExtractedInvoiceEntry(InvoiceModel):
    """Model-authored fields only; service code assigns the stable entryId.

    The extraction boundary uses JSON numbers instead of ``Decimal``. Pydantic's
    Decimal JSON schema contains a look-ahead regex that CoreWeave's constrained
    decoding grammar cannot compile. ``InvoiceFields`` converts these values to
    Decimal immediately after extraction, before validation or calculations.
    """

    name: str
    quantity: float
    price: float
    incrementalAdjustment: float = 0.0
    memo: str | None = None


class InvoiceDiscount(InvoiceModel):
    type: Literal["percentage", "fixed"] | None = None
    value: Decimal | None = None
    amount: Decimal | None = None


class ExtractedInvoiceDiscount(InvoiceModel):
    type: Literal["percentage", "fixed"] | None = None
    value: float | None = None
    amount: float | None = None


class InvoiceMemos(InvoiceModel):
    vendor: str | None = None
    managementCompany: str | None = None
    propertyManager: str | None = None


class InvoiceFields(InvoiceModel):
    subject: str
    vendor: InvoiceVendor
    refNumber: str
    paymentDueDate: str | None = None
    expensePeriod: ExpensePeriod
    entries: list[InvoiceEntry]
    discount: InvoiceDiscount | None = None
    memos: InvoiceMemos
    glAccount: str | None = None
    attachments: list[str] = Field(default_factory=list)
    vendorAttachments: list[str] = Field(default_factory=list)


class ExtractedValidation(InvoiceModel):
    hstTaxes: float | None = None
    totalAmount: float | None = None


class InvoiceExtractionDocument(InvoiceModel):
    subject: str
    vendor: InvoiceVendor
    refNumber: str
    paymentDueDate: str | None = None
    expensePeriod: ExpensePeriod
    entries: list[ExtractedInvoiceEntry]
    discount: ExtractedInvoiceDiscount | None = None
    memos: InvoiceMemos
    glAccount: str | None = None
    attachments: list[str] = Field(default_factory=list)
    vendorAttachments: list[str] = Field(default_factory=list)
    validation: ExtractedValidation = Field(alias="_validation")


INVOICE_REQUIREMENTS: dict[str, Any] = {
    "version": "bos-invoice-v1",
    "supported_operations": ["create_draft", "edit_draft"],
    "attachment_rules": {
        "required_type": "application/pdf",
        "one_pdf_per_draft": True,
        "replacement_pdf_is_new_draft": True,
    },
    "writable_fields": [
        "subject",
        "vendor.name",
        "vendor.contact",
        "vendor.contactInfo",
        "vendor.cra",
        "vendor.isRegistered",
        "refNumber",
        "paymentDueDate",
        "expensePeriod",
        "entries",
        "discount",
        "memos",
        "glAccount",
    ],
    "required_fields": [
        "subject",
        "vendor.name",
        "refNumber",
        "expensePeriod.type",
        "entries",
    ],
    "read_only_fields": [
        "vendor.vendorProfileId",
        "attachments",
        "vendorAttachments",
        "_validation",
        "_runtime_s",
        "entryId",
    ],
    "enums": {
        "expensePeriod.type": ["ONE_TIME", "RECURRING"],
        "discount.type": ["percentage", "fixed"],
    },
    "validation": {
        "hst_rate": "0.13",
        "tolerance": "0.02",
        "flagged_drafts_are_reviewable": True,
    },
}
