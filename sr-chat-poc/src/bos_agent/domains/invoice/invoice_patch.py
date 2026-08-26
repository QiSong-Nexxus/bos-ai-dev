"""Typed, bounded patch operations for Invoice UI drafts."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import Field

from bos_agent.schemas import StrictModel


class InvoiceSimpleFieldUpdates(StrictModel):
    subject: str | None = None
    refNumber: str | None = None
    paymentDueDate: str | None = None
    glAccount: str | None = None


class ContactUpdates(StrictModel):
    name: str | None = None
    title: str | None = None
    email: str | None = None
    phone: str | None = None
    clear_fields: list[Literal["name", "title", "email", "phone"]] = Field(
        default_factory=list
    )


class ContactInfoUpdates(StrictModel):
    street1: str | None = None
    city: str | None = None
    province: str | None = None
    postalCode: str | None = None
    country: str | None = None
    clear_fields: list[
        Literal["street1", "city", "province", "postalCode", "country"]
    ] = Field(default_factory=list)


class VendorUpdates(StrictModel):
    name: str | None = None
    cra: str | None = None
    isRegistered: bool | None = None
    clear_fields: list[Literal["cra"]] = Field(default_factory=list)
    contact: ContactUpdates | None = None
    contactInfo: ContactInfoUpdates | None = None


class ExpensePeriodUpdates(StrictModel):
    type: Literal["ONE_TIME", "RECURRING"] | None = None
    fromDate: str | None = None
    toDate: str | None = None
    clear_fields: list[Literal["fromDate", "toDate"]] = Field(default_factory=list)


class MemoUpdates(StrictModel):
    vendor: str | None = None
    managementCompany: str | None = None
    propertyManager: str | None = None
    clear_fields: list[
        Literal["vendor", "managementCompany", "propertyManager"]
    ] = Field(default_factory=list)


class DiscountUpdates(StrictModel):
    type: Literal["percentage", "fixed"] | None = None
    value: Decimal | None = None
    amount: Decimal | None = None


class InvoiceEntryCreate(StrictModel):
    name: str
    quantity: Decimal
    price: Decimal
    incrementalAdjustment: Decimal = Decimal("0")
    memo: str | None = None


class InvoiceEntryUpdate(StrictModel):
    entry_id: str
    name: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    incrementalAdjustment: Decimal | None = None
    memo: str | None = None
    clear_memo: bool = False


class InvoiceDraftPatch(StrictModel):
    expected_version: int = Field(ge=0)
    set_fields: InvoiceSimpleFieldUpdates = Field(
        default_factory=InvoiceSimpleFieldUpdates
    )
    clear_fields: list[Literal["paymentDueDate", "glAccount"]] = Field(
        default_factory=list
    )
    vendor: VendorUpdates | None = None
    expense_period: ExpensePeriodUpdates | None = None
    memos: MemoUpdates | None = None
    discount: DiscountUpdates | None = None
    clear_discount: bool = False
    add_entries: list[InvoiceEntryCreate] = Field(default_factory=list)
    update_entries: list[InvoiceEntryUpdate] = Field(default_factory=list)
    remove_entry_ids: list[str] = Field(default_factory=list)

    def changed_sections(self) -> list[str]:
        sections = list(self.set_fields.model_dump(exclude_none=True))
        sections.extend(f"clear:{field}" for field in self.clear_fields)
        for name in ("vendor", "expense_period", "memos", "discount"):
            if getattr(self, name) is not None:
                sections.append(name)
        if self.clear_discount:
            sections.append("clear:discount")
        if self.add_entries:
            sections.append("entries:add")
        if self.update_entries:
            sections.append("entries:update")
        if self.remove_entry_ids:
            sections.append("entries:remove")
        return sections
