# Invoice Draft Create and Edit Integration Plan

> **Implementation status:** The local POC create/edit scope described here is
> implemented. Durable storage, asynchronous extraction, and Product Invoice
> persistence remain deferred as documented below.

## Purpose

Add Invoice as a second registered BuildingOS agent domain. A user uploads one PDF,
the invoice extraction pipeline produces a structured candidate, and the application
renders a reviewable Invoice UI draft. The user can then ask the agent to make typed,
version-checked edits to that draft.

The shared agent and Invoice extraction both use the existing Qwen/OpenRouter model
stack. Invoice extraction remains a separate backend service with its own prompt,
schema, timeout, and tests; it does not reuse the conversational agent invocation.
The Gemini client and API key are removed from the integrated application.

This phase supports only:

- `create_draft` from one user-uploaded invoice PDF; and
- `edit_draft` for the Invoice draft owned by the current active task.

The agent must not save, submit, approve, reject, pay, post, publish, delete, or
otherwise mutate a persisted Product Invoice. Final Product actions remain in the
authenticated BuildingOS UI and backend.

## Current repository findings

### Reusable agent architecture

The current Service Request implementation already provides the correct extension
boundary:

- `DomainModule` contributes a domain key, prompt instructions, and bounded tools;
- `DomainRegistry` combines domains without adding domain logic to `graph.py`;
- `Backend` resolves a service adapter by domain key;
- `AgentRuntimeContext` supplies trusted actor, workspace, permissions, and UI
  context;
- `ActiveTask` is already domain-neutral and supports create/edit continuity;
- `upsert_draft` carries a complete reviewable draft to the UI; and
- typed patches plus optimistic versions prevent whole-object model rewrites.

Invoice should use those seams rather than add invoice branches to the shared graph.

### Reusable invoice prototype assets

The `invoice/` prototype contains useful implementation and test assets:

- digital PDF text extraction with `pypdf`;
- scanned-PDF rendering with PyMuPDF;
- extraction prompts and structured-output schema currently connected to Google
  GenAI, which will be migrated to the existing Qwen/OpenRouter stack;
- a Product-shaped invoice JSON field baseline;
- deterministic arithmetic validation code;
- digital and scanned sample invoices;
- cached expected outputs; and
- batch results covering 22 PDFs, with the latest recorded run reporting 21 passed
  and 1 failed.

These are valuable extraction fixtures and algorithms, but the prototype is not yet
safe to import directly into the agent process.

### Gaps that must be addressed

| Area | Current state | Required integration behavior |
| --- | --- | --- |
| Input | Filesystem path supplied to a script | Trusted current-turn attachment reference |
| API shape | Synchronous CLI/batch function | Injectable extraction service with structured result/error |
| Models | Nested dictionaries and JSON Schema | Strict Pydantic v2 request, draft, patch, and report models |
| Money | Mostly `float` | `Decimal` during extraction normalization and validation |
| Cache | Local files keyed by filename | Disabled for requests or keyed by workspace + content digest |
| Validation | Recomputes a fixed Ontario 13% HST | Preserve that code behavior for V1 and surface mismatches for review |
| Draft storage | None | Workspace-scoped authoritative UI draft store with versions |
| Security | Raw path and local output files | No user path input; no raw PDF, OCR, or invoice JSON returned to chat |
| Latency | Roughly 64–134 seconds per uncached PDF in prototype notes | Progress-aware execution and an eventual asynchronous job boundary |
| UI | Service Request-specific renderer and GET route | Domain-aware draft loading and Invoice review renderer |
| Tests | Batch extraction reports only | Offline unit, tool-contract, graph, authorization, patch, and UI tests |

For this integration, running code is authoritative and the older design documents
do not define implementation requirements. Specifically:

1. the main agent remains `qwen/qwen3.8-27b` through OpenRouter, with the existing
   `qwen/qwen3.6-35b-a3b` fallback;
2. invoice extraction uses a separate OpenRouter client with the same Qwen primary
   model and fallback;
3. `text_to_json.py::INVOICE_SCHEMA` defines the V1 field names; and
4. `validate.py` defines the V1 Ontario HST reconciliation behavior.

The integration should harden types, boundaries, and tests without silently changing
those business rules. A future Product API adapter may require a separately versioned
schema migration, but that is outside this phase.

## Recommended product boundary

```text
User uploads one PDF
        |
        v
Application attachment ingress
  - validates type and size
  - stores bytes outside model state
  - creates scoped attachment reference
        |
        v
Invoice extraction tool
        |
        v
InvoiceExtractionService
  - classify/parse
  - schema map
  - deterministic validation
  - store short-lived extraction receipt
        |
        v
create_invoice_draft
        |
        v
Authoritative UI Draft API
        |
        v
upsert_draft(domain="invoice")
        |
        v
Invoice review panel
        |
        +-- user asks agent to edit --> typed patch --> upsert_draft
        |
        +-- user reviews/saves later through Product UI (out of scope)
```

The Qwen agent chooses the current attachment and requests an extraction, but it never
receives a filesystem path, raw PDF bytes, storage credentials, or an unrestricted
Invoice mutation. Extraction receipts, attachment IDs, draft IDs, and versions are
internal tool/state values and must not appear in user-facing chat.

### Model responsibilities

Keep the two model responsibilities separate:

| Responsibility | Model path |
| --- | --- |
| Conversation, intent, tool use, clarification, and edit patch generation | Existing Qwen/OpenRouter agent stack |
| Digital invoice text-to-JSON mapping | Dedicated Qwen/OpenRouter extraction client with strict structured output |
| Scanned-PDF reading | Existing OpenRouter `file-parser` with `mistral-ocr`, followed by the same Qwen structured mapper |

Do not add a second agent model or route agent decisions through the invoice
extractor. The extractor returns structured data to backend service code, not prose
to the user.

Use Qwen instead of `openai/gpt-oss-20b` for V1. GPT-OSS supports structured output
but does not support image input, according to the
[official model page](https://developers.openai.com/api/docs/models/gpt-oss-20b).
It would therefore cover only the text-to-JSON stage and require a different path
for scanned invoices. Qwen plus the already-configured OpenRouter PDF parser gives
the application one provider/model stack for both paths. GPT-OSS can be evaluated
later as an optional text-mapping challenger, not a production fallback.

## V1 behavior

### Create flow

1. User requests an Invoice draft and attaches one PDF.
2. Agent calls `get_invoice_draft_requirements(operation="create_draft")`.
3. If no PDF is available, ask the user to attach one. If several PDFs are attached,
   ask which one to use; do not batch-create drafts in this phase.
4. Agent calls `extract_invoice_pdf` with the opaque reference for that current-turn
   attachment.
5. The service parses, maps, canonicalizes, and validates the invoice, then retains
   the candidate behind a short-lived, actor/workspace/attachment-scoped extraction
   receipt.
6. Agent calls `create_invoice_draft` with that receipt.
7. The service creates version 1 of the UI draft and emits `upsert_draft` with
   `domain: "invoice"`.
8. Agent tells the user the draft is ready for review. It must not claim the Invoice
   was saved or submitted.

An arithmetically flagged or partially extracted invoice should normally still
produce a reviewable draft with `review.status="needs_attention"` and safe issue
codes. The exact workflow exists so users can correct uncertain extraction. Creation
should fail only when the file is unreadable, is not an invoice, schema mapping
cannot produce a structurally valid candidate, or authorization fails.

### Edit flow

1. A current, agent-generated Invoice draft is required.
2. Agent calls `read_current_invoice_draft` to load the authoritative version.
3. Agent creates only an `InvoiceDraftPatch`; it never reproduces or replaces the
   whole draft.
4. The service applies the patch to a copy, revalidates the complete candidate, and
   writes it with `expected_version`.
5. On success, the same draft ID receives a newer version and another
   `upsert_draft` event.
6. On a version conflict, reload once and regenerate the patch; never overwrite.

Uploading a different PDF should start a new Invoice draft in this phase. Replacing
the source document of an existing draft is not an edit operation.

## Domain contract

### Domain registration

Register:

```text
key: invoice
display_name: Invoice
operations: create_draft, edit_draft
capabilities:
  - invoice.create_draft
  - invoice.edit_draft
```

Add `INVOICE_DOMAIN` beside `SERVICE_REQUEST_DOMAIN` in
`domains/registry.py`, and register `PlaceholderInvoiceService` in the placeholder
backend. No change should be required in `graph.py`.

### Model-facing tools

Use this minimal tool set:

| Tool | Responsibility |
| --- | --- |
| `get_invoice_draft_requirements` | Return versioned writable fields, patch rules, attachment rules, and review behavior. |
| `extract_invoice_pdf` | Extract one trusted current-turn PDF and return a scoped receipt plus safe status/issue summary. |
| `read_current_invoice_draft` | Load the active task's authoritative Invoice UI draft. |
| `create_invoice_draft` | Turn a valid extraction receipt into a reviewable UI draft. |
| `patch_current_invoice_draft` | Apply a typed, version-checked patch and revalidate the full result. |

Do not expose the batch runner, a general file-path parser, cache controls, model
selection, raw OCR text, a generic JSON replacement tool, or a Product save/submit
mutation to the agent.

### Extraction result

`extract_invoice_pdf` should return only what the agent needs for workflow control:

```json
{
  "extraction_receipt": "internal",
  "review_status": "ready_for_review | needs_attention",
  "issue_codes": ["TOTAL_MISMATCH"],
  "source_file_name": "safe display name",
  "can_create_draft": true
}
```

The complete candidate remains server-side until it is emitted to the UI. Error
messages should use stable codes such as:

- `PDF_ATTACHMENT_REQUIRED`
- `MULTIPLE_PDFS_REQUIRE_SELECTION`
- `ATTACHMENT_NOT_FOUND_OR_INACCESSIBLE`
- `UNSUPPORTED_ATTACHMENT_TYPE`
- `INVOICE_PARSE_FAILED`
- `INVOICE_SCHEMA_MAPPING_FAILED`
- `INVOICE_NOT_DETECTED`
- `EXTRACTION_RECEIPT_EXPIRED`
- `DRAFT_VERSION_CONFLICT`
- `NOT_AUTHORIZED`

### Draft envelope

Use the same generic UI envelope as Service Request:

```json
{
  "object_id": "internal",
  "object_type": "invoice",
  "lifecycle": "ui_draft",
  "version": 1,
  "fields": {},
  "review": {
    "status": "ready_for_review",
    "issues": []
  },
  "source": {
    "file_name": "invoice.pdf",
    "attachment_ref": "internal",
    "content_digest": "internal",
    "parser": "digital | vision"
  },
  "updated_at": "ISO-8601"
}
```

Only `fields` is eligible for a future Product Invoice mutation. `review`, `source`,
extraction diagnostics, `_runtime_s`, and the prototype `_validation` block are UI or
internal metadata and must be stripped by any future submission adapter.

## Invoice field schema

Create `INVOICE_REQUIREMENTS` version `bos-invoice-v1` directly from the running
`INVOICE_SCHEMA` field names:

- `subject`
- `vendor.name`
- `vendor.contact`
- `vendor.contactInfo`
- `vendor.cra`
- `vendor.isRegistered`
- `refNumber`
- `paymentDueDate`
- `expensePeriod`
- `entries`
- `discount`
- `memos`
- `glAccount`

Do not let the model write:

- `vendorProfileId` until an authoritative vendor-resolution tool exists;
- attachment storage identifiers;
- workspace, actor, approval, payment, posting, or audit fields;
- draft identity, lifecycle, or version;
- parser/model metadata; or
- validation results.

Treat `_validation.hstTaxes` and `_validation.totalAmount` as extracted, read-only
review values in V1. They are displayed to help the user assess the invoice but are
not writable patch fields and are not part of a future Product mutation payload.
After an edit, the service reruns the current validator and refreshes the computed
validation fields. Product-side tax derivation and Product mutation mapping remain
deferred.

### Strict normalized models

Define strict Pydantic models with `extra="forbid"`. Normalize:

- money with `Decimal`, explicit rounding, and no binary-float arithmetic;
- dates into one Product-approved ISO representation;
- nullable strings consistently;
- `expensePeriod.type` to `ONE_TIME | RECURRING`;
- discount type to `percentage | fixed`;
- country/province codes only when present in the source; and
- line items with stable draft-local IDs so later edits never depend on array
  position alone.

Unknown source values should stay `null` or produce a review issue. The extraction
model must never invent a vendor, account, date, tax registration, or service period.

### Typed patch design

`InvoiceDraftPatch` should contain:

- `expected_version`;
- `set_fields` for simple top-level writable fields;
- `clear_fields` restricted to nullable fields;
- nested vendor/contact/address updates;
- an explicit expense-period update;
- an explicit discount update or clear operation; and
- line-item operations keyed by stable line-item ID:
  - `add_entries`
  - `update_entries`
  - `remove_entry_ids`

Reject:

- an empty patch;
- setting and clearing the same field;
- duplicate line-item operations;
- removal of a nonexistent line item;
- negative quantity/price unless the running schema and validation tests explicitly
  support a credit line;
- mutation of internal IDs or validation output; and
- any complete replacement object authored by the model.

After every patch, regenerate deterministic review issues from the full candidate.
The model must not decide whether its own financial edit is valid.

## Attachment boundary

The present UI converts attachments directly into model message blocks. That is not
enough for a backend extraction tool because tool code has no trusted handle to the
original upload. Add an application-owned attachment store and expose immutable
metadata through runtime context.

Recommended runtime model:

```python
class AgentAttachment(StrictModel):
    attachment_id: str
    file_name: str
    mime_type: str
    size_bytes: int
    sha256: str
```

The bytes live behind an `AttachmentStore`, not in `AgentState`, the system prompt,
or tool arguments. Tool code resolves `attachment_id` using trusted context and
checks actor, workspace, conversation, expiry, MIME type, size, and digest.

For the local POC, a process-local store or a private temporary directory is enough.
Production should replace it with the application's authenticated upload/object
storage flow. Do not copy uploads into `invoice/data`, and do not cache by filename.

The conversational Qwen invocation may continue receiving the existing attachment
block during the first POC iteration to avoid regressing Service Request attachment
understanding. This means the PDF can be processed twice. A later routing
optimization can send only the safe attachment descriptor to the conversational
agent for Invoice commands while preserving multimodal delivery for other domains.

## Extraction adapter

Define an interface owned by the Invoice domain:

```python
class InvoiceExtractionService(Protocol):
    def extract(self, document: InvoiceSource) -> InvoiceExtractionResult: ...
```

Provide:

- `OpenRouterQwenInvoiceExtractionService` for the refactored real pipeline; and
- `FakeInvoiceExtractionService` for all offline agent and UI tests.

The real adapter keeps the running code's classify/map structure while replacing
only its model transport:

```text
digital PDF -> pypdf text extraction -> Qwen strict Invoice schema mapping
scanned PDF -> OpenRouter mistral-ocr parser -> Qwen strict Invoice schema mapping
```

Configure the extraction client separately even though it uses the same model IDs.
It should use a schema-constrained response, temperature 0, privacy/provider routing
equivalent to the main agent, bounded retries, and a longer extraction timeout. It
must not bind the agent's domain tools.

Reuse from `invoice/`:

- `pypdf` digital extraction;
- PyMuPDF page rendering;
- the structured-output call pattern;
- relevant prompt constraints;
- sample invoices and expected results; and
- deterministic arithmetic helpers while preserving their V1 Ontario HST behavior.

Do not import the scripts through `sys.path`, invoke their `__main__` paths, write
their filename caches, or make normal tests call OpenRouter. Move/refactor the
reusable logic into an importable package with dependency injection and typed
errors. Keep the original corpus as explicit test fixtures with sanitized expected
outputs.

### V1 validation behavior

Use `invoice/pdf_to_json/validate.py` as the behavioral reference:

```text
computed_subtotal = sum(price * quantity + incrementalAdjustment)
taxable = computed_subtotal - discount.amount
computed_tax = round(taxable * 0.13, 2)
computed_total = taxable + computed_tax
```

Compare computed tax and total with extracted `_validation.hstTaxes` and
`_validation.totalAmount` using the existing two-cent tolerance. Internally retain
`Decimal` arithmetic and convert only at the draft serialization boundary.

Add structural checks around the current calculation for required fields, numeric
types, valid expense-period enum values, and nonempty entries. Validation produces
issue codes and display-safe explanations. It never blocks a reviewable draft solely
because arithmetic needs attention.

Supporting non-Ontario or mixed-tax invoices requires a future versioned validator;
do not broaden V1 behavior as part of agent integration.

## Authoritative UI draft service

Generalize the placeholder UI draft boundary so `/api/drafts/{draft_id}` is not
hard-coded to `service_request`.

Recommended approach:

1. Move the thread-safe draft repository to a shared module.
2. Keep domain validation/render/patch behavior in each domain service.
3. Store `object_type` in every draft and load through a workspace-scoped generic
   draft gateway.
4. Preserve the current Service Request class as a compatibility wrapper or update
   its imports and tests in the same change.
5. Continue to reject UI-originated PUT edits in this phase; chat-driven Invoice
   edits use the typed agent patch tool.

The UI event remains:

```json
{
  "type": "upsert_draft",
  "domain": "invoice",
  "previous_version": 1,
  "draft": {}
}
```

`previous_version` is omitted for creation.

## UI changes

Make `renderDraft` dispatch on `draft.object_type` instead of assuming Service
Request fields. Add an Invoice review component that shows:

- source PDF filename and extraction method;
- review status and validation issues;
- subject and invoice/reference number;
- vendor name, contact, address, and tax registration when present;
- payment due date and expense period;
- line-item table with quantity, unit price, adjustment, and amount;
- discount;
- computed subtotal plus the extracted and computed HST/total review values;
- memos and GL account; and
- collapsible full draft JSON for the POC.

Continue to refetch the authoritative draft after every `upsert_draft` event. Keep
Save/Submit disabled because Product persistence is outside this phase.

For extraction latency, add a visible processing state. The first local iteration
may keep a synchronous request with a deliberately configured timeout, but the
production boundary should be an asynchronous extraction job:

```text
invoice_extraction_started -> job status/poll -> upsert_draft | extraction_failed
```

Do not allow a browser, reverse proxy, or model timeout to produce a second Invoice
draft on retry; draft creation and extraction jobs need idempotency keys.

## File-level implementation map

### New Invoice domain

```text
sr-chat-poc/src/bos_agent/domains/invoice/
├── __init__.py
├── invoice.py                 # instructions, tools, task/UI-event updates
├── invoice_schema.py          # strict draft models + INVOICE_REQUIREMENTS
├── invoice_patch.py           # typed nested and line-item patch operations
├── invoice_service.py         # receipts, validation, render, read, patch
└── invoice_extraction.py      # extraction protocol, Qwen adapter, fake adapter
```

### Shared/runtime changes

- `bos_agent/schemas.py` — add immutable attachment descriptors to trusted runtime
  context; keep raw bytes out of graph state.
- `bos_agent/runtime.py` — add Invoice capabilities and scoped attachment context.
- `bos_agent/domains/registry.py` — register `INVOICE_DOMAIN` and Invoice service.
- `bos_agent/ui_draft_api.py` — shared workspace-scoped placeholder draft store.
- `bos_agent/attachments.py` — trusted attachment store and access checks.
- `bos_agent/settings.py` — add separate Qwen Invoice extraction model, fallback,
  PDF parser, retries, timeout, and validation tolerance settings while reusing the
  existing OpenRouter provider/privacy policy.
- `sr-chat-poc/requirements.txt` — add a pinned `pypdf` dependency. The integrated
  path does not require `google-genai`; PyMuPDF is unnecessary when scanned PDFs use
  the OpenRouter PDF parser.

### Application/UI changes

- `ui/server.py` — store validated uploads, inject descriptors into runtime, and use
  a domain-neutral draft GET path.
- `ui/static/app.js` — dispatch Service Request versus Invoice rendering.
- `ui/static/index.html` — add the Invoice review layout and processing state.
- `ui/static/styles.css` — line-item table, totals, and warning styles.

### Tests

Add Invoice tests under `bos_agent/tests` and `ui/tests`; keep real model regression
tests separate and opt-in.

## Implementation sequence

### Phase 0 — freeze the code-derived V1 contract

1. Generate strict models from `text_to_json.py::INVOICE_SCHEMA`.
2. Publish `INVOICE_REQUIREMENTS` version `bos-invoice-v1` with the code's required
   fields, date format, enums, and nullable behavior.
3. Record `_validation` and `_runtime_s` as non-writable review/internal metadata.
4. Add separate Invoice extraction settings that default to the existing Qwen
   primary/fallback and `mistral-ocr` PDF parser.

Exit condition: the running extraction code has one strict, versioned representation
for backend normalization, UI review, and typed edits.

### Phase 1 — harden extraction

1. Refactor the prototype into the injectable extraction interface.
2. Replace float validation with `Decimal`.
3. Remove filename cache dependence and path input from request handling.
4. Implement structural, required-field, line-item, and total reconciliation reports.
5. Add offline golden tests using representative digital and scanned PDFs.
6. Keep live OpenRouter extraction tests opt-in and exclude credentials/results from
   source control.

Exit condition: a byte stream produces a strict candidate and validation report, and
the full offline suite uses no network.

### Phase 2 — trusted attachments and Invoice domain

1. Add attachment storage/reference handling.
2. Implement requirements, extract, read, create, and patch tools.
3. Implement scoped, expiring extraction receipts.
4. Add Invoice capabilities and register the domain/backend.
5. Verify no Invoice Product mutation is bound to the model.

Exit condition: a deterministic test model can create and edit an Invoice draft
through the shared graph without changing `graph.py`.

### Phase 3 — shared draft API and UI

1. Generalize draft storage and GET routing without regressing Service Requests.
2. Render Invoice drafts and validation issues.
3. Add processing/failure states.
4. Keep Save/Submit unavailable.

Exit condition: upload -> extraction -> Invoice review -> chat edit -> updated review
works in the local browser with the same draft ID and an incremented version.

### Phase 4 — production readiness

1. Replace process-local attachment/draft/receipt stores with authenticated services.
2. Move long extraction to a durable asynchronous worker.
3. Add idempotency, retry policy, structured metrics, redacted logging, retention,
   deletion, residency, and audit controls.
4. Calibrate extraction quality and review issues on a labeled invoice set.

This phase still does not expose save, submit, approval, payment, or posting tools to
the agent.

## Test plan

### Schema and extraction

- digital PDF and scanned PDF success;
- multi-page invoice with non-billing attachments;
- malformed/encrypted/unreadable PDF;
- non-invoice PDF;
- missing optional and required values;
- Ontario HST pass, mismatch, rounding tolerance, and no-tax mismatch behavior;
- discount and incremental adjustment;
- multiple line items and rounding edges;
- strict rejection of extra/hallucinated keys; and
- no network in normal unit tests.

### Tool and security contracts

- create/edit capability denial;
- attachment belongs to another actor/workspace/conversation;
- expired or reused receipt;
- path traversal/path input is impossible;
- raw OCR and invoice JSON do not enter chat responses;
- no save/submit/pay/approve/delete tool is registered;
- only the active task's Invoice draft can be edited; and
- selecting an unrelated visible draft grants no authority.

### Patch behavior

- simple field set and nullable clear;
- nested vendor/contact/address edit;
- add/update/remove line item by stable ID;
- empty/contradictory/invalid patch rejection;
- full-candidate revalidation after edit;
- version conflict and reload behavior; and
- source/validation/internal metadata cannot be model-written.

### Graph and UI

- registry exposes both Service Request and Invoice prompts/tools;
- one-turn upload/create flow;
- missing-PDF and multiple-PDF clarification;
- active-task continuation for a short edit request;
- Service Request regression suite remains green;
- Invoice `upsert_draft` is refetched and rendered; and
- same draft ID plus incremented version after edit.

## Acceptance criteria

The phase is complete when:

1. A permitted user can attach one invoice PDF and receive one reviewable Invoice UI
   draft.
2. Digital and scanned PDFs use the dedicated Invoice extraction adapter, not
   model-authored free-form draft JSON.
3. Extraction uncertainty appears in the UI without preventing review.
4. A follow-up edit changes only typed writable fields, revalidates the draft, keeps
   the same draft ID, and increments its version.
5. Actor/workspace/attachment/receipt/draft scope is enforced by service code.
6. The agent exposes no Invoice save, submit, approve, payment, posting, or deletion
   action and never claims those actions occurred.
7. The shared graph remains domain-neutral and existing Service Request tests pass.
8. Offline tests cover extraction, tools, security, patches, graph flow, and UI
   routing; live model tests are optional and explicitly invoked.

## Explicitly deferred

- Product Invoice persistence or `CREATE_INVOICE` mutation;
- approval/rejection workflows;
- payment, accounting posting, and journal entries;
- searching or editing persisted Invoices;
- vendor-profile matching and creation;
- GL-account lookup or recommendation;
- purchase-order matching;
- duplicate-invoice detection across Product data;
- batch/multi-invoice creation;
- UI-originated direct field editing; and
- replacing the source PDF on an existing draft.
