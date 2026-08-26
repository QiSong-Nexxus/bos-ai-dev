# BuildingOS Draft Agent POC

This project implements an extensible multimodal LangGraph agent through OpenRouter.
Qwen3.8 27B provides image/PDF understanding, tool use, and request-scope handling,
with Qwen3.6 35B A3B as its model fallback. The agent provides property-management
assistance and prepares reviewable UI drafts.

Service Request and Invoice are registered draft domains. Invoice creation accepts
one uploaded PDF, extracts it with a dedicated Qwen/OpenRouter client, and renders a
reviewable UI draft that supports typed follow-up edits.

## Product boundary

The agent can:

- collect information over multiple turns;
- validate domain-specific fields and references;
- create a draft for the UI; and
- revise that draft when the user asks for changes.

The agent cannot save, publish, submit, send, approve, dispatch, or delete a
BuildingOS object. The user performs those operations through the UI and its normal
authenticated APIs.

```text
User request -> main agent
                    ├── unrelated -> fixed scope reminder
                    └── allowed -> prepares/edits draft -> visible_objects/UI
                                                               |
                                                               +-> user reviews,
                                                                   saves, publishes
```

## Architecture

The shared agent core does not know Service Request fields:

```text
Shared core
├── LangGraph agent/tool loop
├── main-agent scope policy
├── OpenRouter model/provider configuration
├── authenticated runtime context
├── active-task continuity
├── domain registry
└── shared task-state tool

Registered domains
├── service_request
│   ├── workflow prompt section
│   ├── field and location validation
│   └── read/create/update UI-draft tools
└── invoice
    ├── trusted PDF extraction through Qwen/OpenRouter
    ├── Ontario HST review validation
    └── read/create/typed-patch UI-draft tools
```

The domain registry combines each module's tools and prompt instructions when the
graph is built. Adding a domain does not require changing the graph loop.

Key files:

- `src/bos_agent/graph.py` — shared LangGraph and OpenRouter tool loop
- `src/bos_agent/prompt.py` — domain-neutral workflow and safety rules
- `src/bos_agent/schemas.py` — generic active-task and runtime state
- `src/bos_agent/tools.py` — shared task-state tool and tool helpers
- `src/bos_agent/domains/base.py` — `DomainModule` and `DomainRegistry`
- `src/bos_agent/domains/registry.py` — currently enabled domains
- `src/bos_agent/domains/service_request/service_request.py` — SR prompt and tools
- `src/bos_agent/domains/service_request/service_request_schema.py` — SR draft schema
- `src/bos_agent/domains/service_request/service_request_service.py` — SR service
- `src/bos_agent/domains/service_request/service_request_patch.py` — typed patches
- `src/bos_agent/domains/service_request/ui_draft_api.py` — placeholder UI GET/POST API
- `src/bos_agent/domains/invoice/` — Invoice schema, extraction, service, tools, and patches
- `src/bos_agent/attachments.py` — trusted process-local attachment storage
- `src/bos_agent/ui_draft_api.py` — shared authoritative UI draft placeholder
- `src/bos_agent/backend.py` — domain-agnostic service registry and response envelope
- `src/bos_agent/runtime.py` — placeholder authenticated user context
- `src/bos_agent/cli.py` — local terminal interface

## Current Service Request tools

| Tool | Boundary |
| --- | --- |
| `get_service_request_draft_requirements` | Read draft fields and rules. |
| `get_service_request_location_groups` | Read predefined groups for a building. |
| `resolve_service_request_location` | Resolve buildings, units, and residents. |
| `confirm_service_request_building` | Confirm a building inferred from units. |
| `validate_service_request_draft` | Validate a complete candidate without creating a UI object. |
| `read_current_service_request_draft` | GET the current agent-generated draft. |
| `create_service_request_draft` | Emit a new reviewable UI draft; never save it. |
| `patch_current_service_request_draft` | Apply a typed patch and POST the full UI draft. |
| `transition_active_task` | Update conversation continuity only. |

Tools use an `ok/data/error/meta` envelope. Expected failures include a safe message,
machine-readable code, and suggested action. Runtime actor, workspace, capability,
and building access are hidden from the model.

## Current Invoice tools

| Tool | Boundary |
| --- | --- |
| `get_invoice_draft_requirements` | Read the code-derived Invoice draft fields and rules. |
| `extract_invoice_pdf` | Extract one trusted current-turn PDF and retain the candidate behind a scoped receipt. |
| `read_current_invoice_draft` | Load the active agent-generated Invoice draft. |
| `create_invoice_draft` | Emit a reviewable Invoice UI draft; never save or submit it. |
| `patch_current_invoice_draft` | Apply a typed, version-checked Invoice patch and rerun validation. |

The extraction client uses `qwen/qwen3.8-27b` with the existing Qwen fallback.
Digital PDFs are read with `pypdf`; scanned PDFs use the configured OpenRouter PDF
parser before Qwen maps the content to the strict Invoice schema. Extracted HST and
total values are review-only. The current deterministic validator preserves the
prototype's Ontario 13% HST and two-cent tolerance behavior.

## Setup

Python 3.10 or newer is required; Python 3.12 is recommended.

```bash
cd sr-chat-poc
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `OPENROUTER_API_KEY` in `.env`. The default main model is
`qwen/qwen3.8-27b`, with `qwen/qwen3.6-35b-a3b` as an API-level fallback. Main
requests are restricted to Parasail, Venice, and CoreWeave and require providers
that support every requested parameter. They are tried in that preference order.
Data collection is denied and zero data retention is required.

Configure the model stack with:

```dotenv
OPENROUTER_MAIN_MODEL=qwen/qwen3.8-27b
OPENROUTER_MAIN_FALLBACK_MODELS=qwen/qwen3.6-35b-a3b
OPENROUTER_MAIN_TEMPERATURE=0
OPENROUTER_MAIN_REASONING_EFFORT=low
OPENROUTER_MAIN_MAX_OUTPUT_TOKENS=4096
OPENROUTER_MAIN_PROVIDERS=parasail,venice,coreweave
OPENROUTER_PDF_ENGINE=mistral-ocr
OPENROUTER_INVOICE_TIMEOUT_SECONDS=180
OPENROUTER_INVOICE_MAX_RETRIES=2
# Optional overrides; Invoice extraction otherwise inherits the main model stack.
# OPENROUTER_INVOICE_MODEL=qwen/qwen3.8-27b
# OPENROUTER_INVOICE_FALLBACK_MODELS=qwen/qwen3.6-35b-a3b
```

The CLI prints both the agent and Invoice extraction model stacks at startup so
configuration overrides are visible during testing.

`OPENROUTER_PDF_ENGINE` accepts `mistral-ocr`, `cloudflare-ai`, or `native`.
Mistral OCR handles scanned and visual PDFs and is billed separately by OpenRouter;
Cloudflare AI provides free PDF-to-Markdown extraction. `native` only works with a
model that accepts PDF files natively, so it is not appropriate for the default
Qwen model.

The main agent handles scope using the same conversation history, active task,
selected UI object, attachments, registered-domain instructions, and tools used for
the request itself. For unrelated requests it calls no tools and returns the fixed
property-management scope reminder.

## Run

```bash
PYTHONPATH=src python -m bos_agent.cli
```

Example:

```text
Create a Service Request draft for a leaking kitchen sink in unit 101 at Maple Heights.
```

Invoice example:

```text
/attach ./vendor-invoice.pdf
Create an Invoice draft from this PDF.
```

After the draft appears, a follow-up such as `Change the subject to May elevator
maintenance` applies a typed patch to the same Invoice draft and increments its
version.

For a one-command CLI smoke test:

```bash
PYTHONPATH=src python -m bos_agent.cli \
  --attach ../invoice/data/invoices/Invoice_7907_from_Wildlife_Solutions.pdf \
  --query "Create an Invoice draft from the attached PDF"
```

Interactive CLI helpers include `/attachments` to inspect the queued files and
`/draft` to print the latest authoritative draft after creating or editing it.

The terminal prints an `upsert_draft` UI event. Asking to change the title should
produce another `upsert_draft` event with the same draft ID and a newer version.
Nothing is saved or published by the agent.

Queue one or more local images or PDFs before entering the request:

```text
/attach ./inspection-photo.jpg
/attach ./inspection-report.pdf
Create a Service Request draft from these inspection files.
```

The local POC accepts PDF, JPEG, PNG, WebP, and GIF files up to 20 MB each. Files are
base64-encoded for the main agent's OpenRouter request. Use `/clear` to discard
queued attachments.

An unrelated query such as `Who won the hockey game?` should return only:

```text
I can only help with property-management tasks and BuildingOS drafts.
```

The bundled fixture exposes Maple Heights (`BLDG-001`) and Lakeview Residences
(`BLDG-002`) to the demo user.

## Test

Tests use a deterministic model and do not call OpenRouter:

```bash
PYTHONPATH=src python -m unittest discover -s src/bos_agent/tests -v
```

To run the live OpenRouter workflow and report the time spent in every CLI graph
step, run:

```bash
python tests/test_connection.py
```

Pass a different prompt with `--query "..."` or emit a machine-readable report
with `--json`. This diagnostic uses the configured OpenRouter account and may incur
model usage charges; it is intentionally excluded from the offline unit-test suite.

## Add another draft domain

For another domain such as communication:

1. Create a module under `src/bos_agent/domains/`.
2. Define narrowly scoped requirements, validation, read-draft, create-draft, and
   update-draft tools appropriate to that domain.
3. Add a domain-specific workflow prompt that states its required fields and rules.
4. Export a `DomainModule` containing the prompt and tool tuple.
5. Register it in `src/bos_agent/domains/registry.py`.
6. Add authenticated capabilities such as `invoice.create_draft` and
   `invoice.edit_draft` to the application runtime context.
7. Add contract and graph tests. Confirm that the module exposes no save, publish,
   send, approval, or deletion tool.

Shared state uses generic `domain`, `operation`, `collected_fields`, `resolved_refs`,
and `artifact` fields, so a new domain should not require a new graph-state shape.

## Production replacements

Before production use, replace:

1. `SERVICE_REQUEST_REQUIREMENTS` with the authoritative draft schema API.
2. `PlaceholderServiceRequestService` with an authoritative domain adapter.
3. `create_demo_context` with server-authenticated actor, workspace, capabilities,
   visible objects, selected object, and building access.
4. Synthetic unit IDs with stable BuildingOS identity IDs and minimal resident data.
5. `InMemorySaver` with a persistent LangGraph checkpointer.
6. Process-local validation/location receipts with scoped, expiring server receipts.
7. Terminal `ui_events` with the frontend event contract that updates
   `visible_objects`.

The placeholder backend retains only temporary validation and location receipts. It
does not contain APIs for saving or publishing product objects.
