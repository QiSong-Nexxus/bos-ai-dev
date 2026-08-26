# Invoice Draft Create and Edit Structure

## Purpose and boundary

The Invoice domain creates a reviewable UI draft from one user-uploaded PDF and
applies typed follow-up edits to the active agent-generated draft.

The agent cannot save, submit, approve, reject, pay, post, publish, or delete an
Invoice. No Product Invoice mutation is registered as a model-facing tool.

## Runtime flow

```text
PDF upload
  -> application validates and stores bytes
  -> trusted AgentAttachment descriptor enters runtime context
  -> extract_invoice_pdf
  -> dedicated Qwen/OpenRouter extraction adapter
       digital: pypdf -> Qwen schema mapping
       scanned: mistral-ocr -> Qwen schema mapping
  -> scoped, single-use extraction receipt
  -> create_invoice_draft
  -> shared authoritative UI draft repository
  -> upsert_draft(domain="invoice")
  -> Invoice review panel
  -> typed patch request -> revalidation -> newer upsert_draft version
```

Raw upload bytes never enter graph state or tool arguments. The model receives an
opaque attachment ID from trusted runtime metadata. The service verifies actor,
workspace, conversation, MIME type, and current-turn visibility before extraction.

## Registered tools

| Tool | Behavior |
| --- | --- |
| `get_invoice_draft_requirements` | Reads `bos-invoice-v1` rules. |
| `extract_invoice_pdf` | Extracts one trusted PDF and returns a scoped receipt plus safe issue codes. |
| `read_current_invoice_draft` | Reads only the Invoice draft in the current active task. |
| `create_invoice_draft` | Creates version 1 of a reviewable UI draft. |
| `patch_current_invoice_draft` | Applies typed edits with optimistic version checking. |

Capabilities are `invoice.create_draft` and `invoice.edit_draft`.

## Draft and validation contract

The V1 schema follows the running `invoice/pdf_to_json/text_to_json.py` field names:

- subject, reference number, due date, and expense period;
- vendor name, contact, address, CRA number, and registration flag;
- entries with stable draft-local `entryId` values;
- discount, memos, and GL account; and
- read-only reported HST and grand total review values.

Application-owned vendor profile and attachment identities are cleared from model
output. Parser metadata, content digest, validation output, runtime, object identity,
lifecycle, and version are not writable fields.

Validation preserves the prototype behavior:

```text
subtotal = sum(price * quantity + incrementalAdjustment)
taxable = subtotal - discount.amount
computed HST = round(taxable * 0.13, 2)
computed total = taxable + computed HST
tolerance = 0.02
```

A mismatch produces `review.status="needs_attention"`; it does not prevent the UI
draft from being created. Structural extraction failure, inaccessible attachment,
expired receipt, or authorization failure prevents creation.

## Edit behavior

`InvoiceDraftPatch` supports:

- simple top-level set/clear operations;
- nested vendor, contact, address, expense-period, memo, and discount updates; and
- add, update, or remove line items using stable entry IDs.

The service rejects empty or contradictory patches, unknown/duplicate line-item
references, complete replacement objects, and stale versions. It validates the full
candidate after every edit and keeps the same draft ID while incrementing its
version.

## Shared infrastructure

- `attachments.py` owns process-local trusted upload bytes.
- `schemas.py` exposes immutable attachment metadata in runtime context.
- `ui_draft_api.py` stores authoritative drafts for all registered domains.
- `domains/registry.py` registers Service Request and Invoice services against the
  same draft repository.
- `ui/server.py` persists uploads, injects attachment descriptors, and provides a
  domain-neutral draft GET route.
- `ui/static/app.js` dispatches rendering by `object_type`.

All stores are process-local placeholders. Restarting the application clears
attachments, receipts, drafts, and LangGraph conversation checkpoints.

## Test coverage

Offline tests cover:

- valid and flagged extraction results;
- single-use and cross-conversation receipt/attachment boundaries;
- MIME type and capability checks;
- typed field and line-item edits;
- full-candidate revalidation and version conflicts;
- active-task-only editing;
- complete graph extraction/create flow;
- absence of Product mutation tools;
- trusted UI upload metadata; and
- domain-neutral draft loading and Invoice renderer presence.

Live OpenRouter extraction remains opt-in and may incur usage charges.

## Deferred production work

- durable authenticated upload, receipt, draft, and checkpoint storage;
- asynchronous extraction jobs and progress events;
- Product Invoice save/submit/approval/payment APIs;
- vendor and GL-account lookup;
- purchase-order matching and duplicate detection;
- persisted Invoice search/editing;
- batch Invoice creation; and
- tax rules beyond the current Ontario HST validator.
