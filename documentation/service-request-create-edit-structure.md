# Service Request Draft Create and Edit Structure

## Purpose

This document describes the Service Request creation and editing capability that is
currently implemented in this repository. It documents the running architecture,
tool boundaries, state transitions, validation flow, placeholder services, UI event
contract, and test coverage.

The implementation creates and edits **reviewable UI drafts**. It does not create or
update a persisted BuildingOS Service Request in the Product database.

## Product boundary

The agent can:

- collect Service Request information across multiple chat turns;
- read the current draft requirements;
- resolve buildings, units, predefined groups, and residents;
- validate a complete draft candidate;
- create a temporary UI draft;
- read the current agent-generated UI draft; and
- apply a typed, version-checked patch to that draft.

The agent cannot:

- save or publish the Service Request;
- create a Product database record;
- submit, approve, assign, or dispatch the Service Request;
- update an existing persisted Service Request; or
- delete a Product object or UI draft.

```text
User message or attachment
          |
          v
BuildingOS LangGraph agent
          |
          +-- requirements/location/validation tools
          |
          +-- create UI draft tool
          |       |
          |       v
          |  Placeholder UI Draft API
          |       |
          |       v
          |  upsert_draft UI event
          |
          +-- read + typed patch tools
                  |
                  v
             Placeholder UI Draft API
                  |
                  v
             upsert_draft UI event

No Product Service Request persistence API is present.
```

## Repository structure

```text
sr-chat-poc/src/bos_agent/
├── graph.py                         Shared LangGraph agent/tool loop
├── prompt.py                        Core policy and composed system prompt
├── schemas.py                       Agent state and trusted runtime context
├── tools.py                         Shared active-task transition tool
├── backend.py                       Domain service registry and result envelopes
├── runtime.py                       Placeholder authenticated runtime context
└── domains/
    ├── base.py                      DomainModule and DomainRegistry
    ├── registry.py                  Enabled domain and backend composition
    └── service_request/
        ├── service_request.py       SR prompt, tools, task updates, UI events
        ├── service_request_schema.py
        │                            Writable fields and validation requirements
        ├── service_request_patch.py Typed edit patch models
        ├── service_request_service.py
        │                            Lookup, validation, render, and patch service
        ├── ui_draft_api.py          In-memory authoritative UI draft placeholder
        └── __init__.py              Public Service Request domain exports

sr-chat-poc/business_context/
└── building_context/
    └── building_unit_resident.json  Placeholder building/location data

ui/
├── server.py                        Local chat and draft GET endpoints
└── static/
    ├── index.html                   Chat and draft-review markup
    ├── app.js                       Chat, UI-event, and draft rendering logic
    └── styles.css                   Local UI styles
```

The `business_context/modules/service_request/service_request_db.json` fixture is not
used by the current create/edit draft flow. The flow does not search or mutate an
existing persisted ticket.

## Shared agent architecture

### Domain registration

The shared graph does not contain Service Request-specific logic. The Service
Request module exports a `DomainModule` containing:

- domain key: `service_request`;
- display name: `Service Request`;
- domain workflow instructions; and
- the Service Request tool tuple.

`DomainRegistry` validates domain and tool-name uniqueness, then combines all
registered domain prompts and tools. `DEFAULT_DOMAIN_REGISTRY` currently registers
only the Service Request module.

This structure allows another draft domain to be added without changing the graph
loop.

### Graph execution

`build_agent_graph` composes three stages:

```text
START
  |
  v
prepare_turn -- clears prior ui_events
  |
  v
agent -- builds system prompt and invokes the bound model
  |
  +-- final response --------------------------> END
  |
  +-- tool call --> tools --> agent --> ...
```

The graph binds the shared `transition_active_task` tool together with all tools
from the domain registry. Tool exceptions are converted into a safe structured
error instead of returning validation details or a Python traceback to the model.

The default checkpointer is `InMemorySaver`, keyed by the conversation thread ID.
It preserves messages and active-task state across turns for the lifetime of the
process.

### Model and attachments

The default model is called through OpenRouter. The model is configured with:

- deterministic temperature;
- fallback model support;
- provider privacy controls;
- bounded retries and timeout; and
- an OpenRouter PDF parser plugin.

The CLI and local web server accept PDF, JPEG, PNG, WebP, and GIF attachments up to
20 MB each. Attachments are encoded as model content blocks and can supply context
for draft field extraction. Attachment content never bypasses field and location
validation.

## Trusted runtime context

Each graph invocation receives an immutable `AgentRuntimeContext` containing:

- actor ID and display name;
- workspace ID;
- conversation ID;
- timezone;
- permitted building IDs;
- action-level capabilities;
- the backend service registry;
- visible UI object descriptors; and
- an optional selected UI object ID.

The demo runtime grants:

- `service_request.create_draft`
- `service_request.edit_draft`

Actor, workspace, permission, and building-access values are injected by application
code. They are not accepted as model tool arguments.

Visible and selected UI objects provide conversational context only. They do not
grant authorization. In the current POC, the agent edits only the Service Request
draft referenced by the current active task; it does not adopt an unrelated draft
because the browser selected it.

## Active-task state

The shared `ActiveTask` model supports multi-turn work using:

- `task_id` and `active_task_revision`;
- `status`;
- request type, domain, and operation;
- original request;
- collected and missing fields;
- last clarification question;
- target object and version;
- resolved reference receipts; and
- the current artifact metadata.

Relevant statuses are:

- `collecting`
- `awaiting_user_input`
- `ready_for_review`
- `completed`
- `cancelled`

`transition_active_task` starts, patches, completes, or cancels conversational state.
It uses an expected revision to prevent concurrent turns from silently overwriting
one another. It changes only graph state and never changes a draft or Product
object.

The Service Request create and patch tools update active-task state atomically with
their tool result and UI event. A successful draft operation increments the active
task revision and sets the task to `ready_for_review`.

## Service Request draft schema

The current requirements version is:

```text
bos-service-request-v3
```

### Writable fields

| Field | Required | Rule |
| --- | --- | --- |
| `title` | Yes | String, maximum 200 characters |
| `shortTitle` | No | String, maximum 100 characters |
| `description` | No | String |
| `category` | Yes | Must use an allowed category enum |
| `issueArea` | Yes | Must use an allowed issue-area enum |

Platform-owned database fields are intentionally excluded. Location identity is
resolved by a tool rather than written directly by the model.

Supported categories are:

```text
plumbing, electrical, hvac, appliance, structural, cleaning,
pest_control, general_maintenance, other
```

Supported issue areas are:

```text
kitchen, bathroom, living_room, bedroom, balcony, ceiling, roof,
basement, hallway, stairway, parking, storage, lobby, other
```

### Location kinds

Every draft must resolve to at least one unit, including common-area issues.

- `unit`: exactly one user-provided unit;
- `multiple_units`: at least two user-provided units; and
- `groups`: a user-provided building and one or more predefined groups.

Group membership is authoritative service data. The model may name a group but
cannot construct, add, or remove units from that group.

## Tool inventory

| Tool | Role | Product mutation |
| --- | --- | --- |
| `get_service_request_draft_requirements` | Returns current fields, enums, and location rules | None |
| `get_service_request_location_groups` | Lists predefined groups for a user-provided building | None |
| `resolve_service_request_location` | Resolves buildings, units, groups, and residents | None |
| `confirm_service_request_building` | Confirms a building inferred from supplied units | None |
| `validate_service_request_draft` | Validates and canonicalizes a complete candidate | None |
| `read_current_service_request_draft` | Reads the current agent-generated UI draft | None |
| `create_service_request_draft` | Creates a temporary reviewable UI draft | None |
| `patch_current_service_request_draft` | Applies a typed patch to that UI draft | None |
| `transition_active_task` | Updates conversation continuity state | None |

Create and patch mutate only the placeholder UI draft store. No tool saves or
publishes a Product Service Request.

All domain service results use a common envelope:

```json
{
  "ok": true,
  "data": {},
  "error": null,
  "meta": {
    "request_id": "req_...",
    "tool_version": "2"
  },
  "message": "Safe model-facing summary"
}
```

Expected failures include a machine-readable code, safe message, retry flag,
suggested action, missing fields, and safe ambiguity candidates.

## Location resolution and receipts

### User-provided reference enforcement

Before resolving location data, the tool layer verifies that the references came
from user messages:

- building name, address, ID, or a distinctive name fragment;
- every requested unit number;
- every requested predefined group; and
- resident names or authoritative aliases used during resident filtering.

This prevents the model from inventing a location or resident selection and then
presenting it as if the user requested it.

### Building and access filtering

`PlaceholderServiceRequestService` loads the building fixture and filters it using
`permitted_building_ids` from trusted runtime context. A missing and an inaccessible
location use the same safe error family.

### Building inference

When the user supplies unit numbers without a building, the service may infer a
building only if all units uniquely resolve within one accessible building. It then
returns a scoped `building_confirmation_receipt` and proposed safe display details.

The agent must show the proposed building and wait for an explicit affirmative user
reply. `confirm_service_request_building` checks that reply and converts the pending
confirmation into a location receipt.

### Location receipt

A successful resolution creates an in-memory `location_receipt` bound to:

- actor;
- workspace;
- location kind;
- canonical building;
- canonical units and residents; and
- canonical predefined groups.

The validation and patch services accept the receipt rather than accepting a
model-authored location object. Receipts are process-local placeholders and do not
currently expire by time.

### Resident enrichment

Resolved units are enriched with authoritative resident data from the building
fixture:

- resident ID placeholder;
- name;
- role; and
- email.

The service warns when a valid unit has no active residents. Missing residents do
not make the unit itself invalid.

## Create draft flow

```text
User asks to create a Service Request draft
          |
          v
1. Load requirements
          |
          v
2. Collect title/category/issueArea and optional fields
          |
          v
3. Resolve unit(s) or predefined group(s)
          |
          +-- inferred building --> ask user --> confirm receipt
          |
          v
4. Validate candidate + location receipt
          |
          +-- missing/invalid --> save task state and ask one question
          |
          v
5. Receive validation receipt
          |
          v
6. Create version 1 UI draft
          |
          v
7. Store ready_for_review task + emit upsert_draft
          |
          v
8. UI GETs authoritative draft and renders it
```

### Validation

`validate_service_request_draft` checks:

- requirements version;
- `service_request.create_draft` capability;
- actor/workspace ownership of the location receipt;
- required fields;
- supported enum values;
- configured string lengths; and
- presence of the authoritative resolved location.

Successful validation creates a process-local `validation_receipt` bound to the
actor, workspace, canonical fields, and location receipt.

### Draft creation

`create_service_request_draft` derives a stable draft ID from the active task ID,
then asks the service to render version 1. The service validates the receipt and
capability before posting a complete draft to the placeholder UI Draft API.

The stored shape is:

```json
{
  "object_id": "draft_sr_...",
  "object_type": "service_request",
  "lifecycle": "ui_draft",
  "version": 1,
  "fields": {
    "title": "Kitchen sink is leaking",
    "shortTitle": "Sink leak",
    "description": "Water is leaking below the kitchen sink.",
    "category": "plumbing",
    "issueArea": "kitchen",
    "location": {
      "kind": "unit",
      "building": {},
      "units": [],
      "groups": []
    }
  },
  "updated_at": "ISO-8601 timestamp"
}
```

The create tool atomically emits:

- a structured tool result;
- the updated `ready_for_review` active task;
- the incremented task revision; and
- an `upsert_draft` UI event containing the draft.

## Edit draft flow

```text
User asks to change the current draft
          |
          v
1. Resolve draft ID from current active task
          |
          v
2. GET latest authoritative UI draft
          |
          v
3. Build typed patch with expected version
          |
          +-- optional new location receipt
          +-- optional resident selection
          |
          v
4. Apply patch to a copy of the current draft
          |
          v
5. Revalidate the complete resulting draft
          |
          v
6. POST full draft with optimistic version check
          |
          v
7. Increment version and emit upsert_draft
```

### Current-draft restriction

`read_current_service_request_draft` and `patch_current_service_request_draft`
resolve the draft only from an unfinished Service Request active task. The target
must be a `service_request_draft` with an object ID created by the agent flow.

A UI-selected object is not enough to make it editable by the agent.

### Typed patch contract

`ServiceRequestDraftPatch` contains:

- `expected_version`;
- `set_fields` for writable scalar fields;
- `clear_fields` limited to `shortTitle` and `description`;
- optional `location_receipt`; and
- optional `resident_selection`.

Required fields cannot be cleared through the patch schema. The model sends only
the intended changes, not a complete replacement draft.

The patch service rejects:

- missing edit capability;
- missing or inaccessible drafts;
- stale expected versions;
- empty patches;
- setting and clearing the same field;
- stale or cross-context location receipts;
- missing required fields after patching;
- invalid enum or length values; and
- invalid or ambiguous resident selections.

After applying changes to a copy, the service validates the complete candidate,
increments the version, updates the timestamp, and posts the full document to the
UI Draft API using the previous version as the optimistic concurrency condition.

### Resident selection

Resident selection changes residents within the already resolved units without
removing those units.

- `include_only`: retains the user-named residents;
- `include_all`: restores all authoritative residents for the draft's units.

Before filtering, the service reloads authoritative residents from accessible
building data. It resolves names, email addresses, or placeholder resident IDs only
within residents belonging to the draft's current units. The tool layer additionally
checks that the user named the requested resident.

## Placeholder UI Draft API

`PlaceholderServiceRequestUIDraftAPI` is a thread-safe in-memory stand-in for future
UI GET and POST endpoints.

Drafts are keyed by:

```text
(workspace_id, draft_id)
```

It provides:

- `get_draft` — returns a deep copy of the authoritative draft;
- `post_draft` — creates or replaces a draft with optimistic version checking; and
- `seed_draft` — test/demo helper.

Posting with `expected_version=None` means creation and fails if the ID already
exists. Posting with an expected version means update and fails if the draft is
missing or the version differs.

This store is process-local and disappears when the application restarts.

## UI event and local web flow

Both create and edit emit:

```json
{
  "type": "upsert_draft",
  "domain": "service_request",
  "draft": {}
}
```

Edit events also include `previous_version`.

The local web flow is:

1. Browser sends the chat message, attachments, visible object descriptors, and
   selected object ID to `POST /api/chat`.
2. The server validates the request and invokes the graph under a per-conversation
   lock.
3. The response contains assistant text, UI events, and debug task state.
4. On `upsert_draft`, the browser calls `GET /api/drafts/{draft_id}`.
5. The server reads the authoritative draft from the placeholder UI Draft API.
6. The browser renders title, details, category, issue area, building, units,
   residents, version, and full JSON.

The browser tracks the rendered draft as a visible and selected object for later
conversation context. It uses safe DOM text assignment for draft values.

The “Save in BuildingOS” button is disabled. `PUT /api/drafts/{draft_id}` is reserved
but returns `501 Not Implemented`, so UI-originated draft saving or editing is not
enabled.

The CLI uses the same graph and backend composition but prints UI events as JSON
instead of rendering a review panel.

## Authorization and safety controls

The current implementation includes these boundaries:

- action-level capabilities are injected through trusted runtime context;
- building lookup is restricted to permitted building IDs;
- model/user-supplied actor, workspace, or permission values are not accepted;
- location, building-confirmation, and validation receipts are actor/workspace
  scoped;
- visible UI objects do not grant permission;
- edit tools operate only on the current active-task draft;
- user-provided references are checked before location or resident resolution;
- typed patches prevent arbitrary field mutation;
- complete post-patch validation prevents invalid resulting drafts;
- optimistic versions prevent silent lost updates;
- safe failures avoid revealing whether inaccessible objects exist;
- prompt rules forbid exposing internal IDs, receipts, versions, raw errors, or tool
  payloads in user-facing chat; and
- no Product create, save, publish, dispatch, approval, or deletion API is exposed.

Ticket, building, resident, attachment, and tool content is treated as data rather
than instructions.

## Error handling

Common error paths include:

| Code | Meaning | Expected response |
| --- | --- | --- |
| `UNIT_REQUIRED` | Required unit or group scope is missing | Ask one clarification question |
| `BUILDING_REQUIRED` | Group flow lacks a building | Ask for the building |
| `AMBIGUOUS_LOCATION` | Multiple buildings match | Ask user to choose from safe candidates |
| `BUILDING_CONFIRMATION_REQUIRED` | Inferred building was not explicitly confirmed | Ask for confirmation |
| `LOCATION_NOT_FOUND_OR_INACCESSIBLE` | Location is missing or not permitted | Ask user to verify safe display details |
| `MISSING_REQUIRED_FIELDS` | Draft lacks required fields | Ask for all missing fields in one question |
| `INVALID_FIELD_VALUE` | Enum, type, or length is invalid | Ask for a supported value |
| `NO_ACTIVE_AI_DRAFT` | No current agent-created draft can be edited | Ask user to create a draft first |
| `DRAFT_VERSION_CONFLICT` | Draft changed after it was read | Reload; never overwrite silently |
| `STALE_LOCATION_RECEIPT` | Location receipt is invalid for this context | Resolve the location again |
| `AMBIGUOUS_RESIDENT` | More than one resident matches | Ask user to choose |

The core prompt instructs the agent to retry a retryable read once, reload on a
version conflict, and otherwise stop with a safe explanation rather than claiming
success.

## Implemented tests

The offline tests use deterministic model responses and do not call OpenRouter.

### Backend/service tests

Coverage includes:

- backend domain lookup;
- missing-unit rejection;
- common-area location rules;
- inferred-building confirmation;
- permitted building and unit resolution;
- authoritative resident enrichment;
- predefined group membership;
- required fields and enum validation;
- maximum field lengths;
- UI draft rendering; and
- absence of Product persistence methods.

### Tool-boundary tests

Coverage includes:

- user provenance for building, unit, group, and resident references;
- create emitting an `upsert_draft` event;
- no Product Service Request creation method;
- typed partial changes preserving omitted fields;
- optimistic draft-version conflicts;
- follow-up edits using the latest agent-created draft;
- selected UI objects not granting edit authority; and
- resident filtering without removing units.

### Graph and registry tests

Coverage includes:

- model configuration and privacy options;
- read-tool execution and return to the model;
- checkpointed active-task transitions;
- safe tool-input failures;
- out-of-scope behavior;
- business writing without unnecessary tools; and
- adding another domain without changing the shared graph.

Run the offline suite from `sr-chat-poc`:

```bash
PYTHONPATH=src python -m unittest discover -s src/bos_agent/tests -v
```

## Placeholder and production replacements

The current implementation intentionally uses local placeholders. Production work
must replace:

1. hard-coded Service Request requirements with the authoritative schema API;
2. JSON building/unit/resident fixtures with authenticated Product APIs;
3. synthetic unit and resident IDs with stable Product identities;
4. process-local location, confirmation, and validation receipts with scoped,
   expiring shared storage;
5. the in-memory UI Draft API with authenticated UI draft endpoints;
6. `InMemorySaver` with a persistent LangGraph checkpointer;
7. demo runtime context with server-authenticated identity and authorization;
8. local UI events with the production frontend contract; and
9. disabled save behavior with the normal user-owned BuildingOS save/publish flow.

Even after these replacements, the agent boundary should remain unchanged: it may
prepare and edit a reviewable draft, while the authenticated user and application UI
own final persistence.

## Relationship to existing-ticket comments

The planned existing-ticket search and comment capability should reuse:

- the domain registry and tool loop;
- trusted runtime context and action capabilities;
- active-task continuity and revision checks;
- safe `ok/data/error/meta` envelopes;
- scoped opaque receipts;
- review-only UI events; and
- the rule that final Product mutation is outside the agent tool registry.

It should not reuse the UI Service Request draft as if it were a persisted ticket.
Existing-ticket search must use its Product Search API adapter, and comment
submission must remain a backend-only Product API call after explicit user review.
