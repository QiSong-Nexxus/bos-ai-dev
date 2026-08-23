# BuildingOS Draft Agent Design

## Goal

Build one extensible property-operations agent that provides business assistance and
prepares reviewable UI drafts. Service Requests are the first domain; invoice and
communication drafts can be registered later.

The agent never saves, publishes, submits, sends, approves, dispatches, or deletes a
BuildingOS product object. Users perform those actions in the application UI.

## Architecture

```text
Trusted runtime context
        |
        v
Shared LangGraph agent core
        |
        +-- low-cost scope guard
        +-- shared task-state tool
        +-- registered domain modules
                |
                +-- prompt instructions
                +-- requirements and validation
                +-- read/create/update UI-draft tools
        |
        v
User reply + draft UI events
```

The shared graph is domain-neutral. A `DomainRegistry` supplies installed domain
instructions and tools when the graph is built.

## Scope guard

Every turn first passes through a small structured classifier. It receives only the
latest query, registered domain keys, and a compact active-task summary. It never
receives the main system prompt, full history, visible objects, collected fields, or
tool schemas.

- `in_scope` and `active_task_continuation` continue to the full agent.
- `out_of_scope` returns one fixed scope response and ends the turn.
- Invalid or unavailable classifier responses retry once and then fail closed.

The default classifier is Gemini 3.5 Flash-Lite with minimal thinking. This keeps
unrelated queries from invoking the larger Gemini 3.6 Flash workflow.

## Agent responsibilities

- Distinguish business assistance from draft-object commands.
- Continue partial tasks across short follow-up messages.
- Use only tools supplied by registered domains.
- Ask one concise clarification question when required information is missing.
- Create or revise a UI draft only after domain validation succeeds.
- Say that a draft is ready for review, never that it was saved or published.
- Reject unavailable domains and actions without simulating them.

## Trusted runtime context

The application injects authenticated actor, workspace, capabilities, building
access, visible objects, and selected object. The model cannot override these values.

Visible objects help resolve phrases such as "this draft" but are not authorization
evidence. Every domain tool checks the relevant capability independently.

## Active-task state

Active-task state is used only when work spans turns. It contains:

- task ID and revision;
- domain and operation;
- collected and missing fields;
- last clarification question;
- resolved reference receipts; and
- the current reviewable draft artifact.

Starting a new task never carries over fields from the previous task. Cancelling a
task never deletes a UI draft.

## Service Request domain

Current capabilities:

- `service_request.create_draft`
- `service_request.edit_draft`

Current tools:

- `get_service_request_draft_requirements`
- `resolve_service_request_location`
- `validate_service_request_draft`
- `read_service_request_draft`
- `create_service_request_draft`
- `update_service_request_draft`

The create/update tools emit versioned `upsert_draft` UI events. They do not call a
Service Request persistence API.

## Adding another domain

Each new domain contributes a `DomainModule` containing:

1. a unique domain key and display name;
2. its workflow prompt section;
3. narrowly scoped requirements and validation tools;
4. exact-draft read, create, and update tools; and
5. domain-specific contract tests.

Register the module in `bos_agent/domains/registry.py` and provide authenticated
`<domain>.create_draft` and `<domain>.edit_draft` capabilities. The shared graph,
state schema, and core prompt should not require modification.

## Production integrations

- Authoritative schemas and conditional requirements for each domain.
- Authenticated runtime context from BuildingOS.
- Authoritative building, unit, identity, and object lookups.
- Frontend contract for applying draft UI events to `visible_objects`.
- Persistent LangGraph checkpoint storage.
- Scoped, expiring validation and reference receipts.
- Trace redaction before sending production data to observability systems.
