# BuildingOS Draft Agent POC

This project implements an extensible LangGraph agent using Gemini 3.6 Flash. The
agent provides property-management assistance and prepares reviewable UI drafts.

Service Requests are the first registered draft domain. Invoice and communication
drafts can be added as independent domain modules later.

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
User request -> low-cost scope guard
                    ├── unrelated -> fixed scope response
                    └── allowed -> agent prepares/edits draft -> visible_objects/UI
                                                                    |
                                                                    +-> user reviews,
                                                                        saves, publishes
```

## Architecture

The shared agent core does not know Service Request fields:

```text
Shared core
├── LangGraph agent/tool loop
├── low-token scope guard
├── Gemini configuration
├── authenticated runtime context
├── active-task continuity
├── domain registry
└── shared task-state tool

Registered domains
└── service_request
    ├── workflow prompt section
    ├── field and location validation
    └── read/create/update UI-draft tools
```

The domain registry combines each module's tools and prompt instructions when the
graph is built. Adding a domain does not require changing the graph loop.

Key files:

- `src/bos_agent/graph.py` — shared LangGraph and Gemini loop
- `src/bos_agent/scope.py` — low-cost property-management scope classifier
- `src/bos_agent/prompt.py` — domain-neutral workflow and safety rules
- `src/bos_agent/schemas.py` — generic active-task and runtime state
- `src/bos_agent/tools.py` — shared task-state tool and tool helpers
- `src/bos_agent/domains/base.py` — `DomainModule` and `DomainRegistry`
- `src/bos_agent/domains/registry.py` — currently enabled domains
- `src/bos_agent/domains/service_request.py` — Service Request prompt and tools
- `src/bos_agent/backend.py` — placeholder lookup and validation services
- `src/bos_agent/runtime.py` — placeholder authenticated user context
- `src/bos_agent/cli.py` — local terminal interface

## Current Service Request tools

| Tool | Boundary |
| --- | --- |
| `get_service_request_draft_requirements` | Read draft fields and rules. |
| `resolve_service_request_location` | Resolve accessible buildings and units. |
| `validate_service_request_draft` | Validate a complete candidate without creating a UI object. |
| `read_service_request_draft` | Read one exact draft from active-task or visible UI context. |
| `create_service_request_draft` | Emit a new reviewable UI draft; never save it. |
| `update_service_request_draft` | Emit a validated revision of one exact UI draft. |
| `transition_active_task` | Update conversation continuity only. |

Tools use an `ok/data/error/meta` envelope. Expected failures include a safe message,
machine-readable code, and suggested action. Runtime actor, workspace, capability,
and building access are hidden from the model.

## Setup

Python 3.10 or newer is required; Python 3.12 is recommended.

```bash
cd sr-chat-poc
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `GOOGLE_API_KEY` in `.env`. `GEMINI_API_KEY` is also accepted. The default model
is `gemini-3.6-flash`. `GEMINI_THINKING_LEVEL` accepts `minimal`, `low`, `medium`, or
`high` and defaults to `medium`.

The pre-agent scope guard defaults to `gemini-3.5-flash-lite` with `minimal`
thinking and a 64-token output ceiling. Configure it separately with:

```dotenv
SCOPE_MODEL=gemini-3.5-flash-lite
SCOPE_THINKING_LEVEL=minimal
SCOPE_MAX_OUTPUT_TOKENS=64
```

The guard receives only the latest query, registered domain keys, and—when
applicable—the active task's status, domain, operation, and last question. It does
not receive conversation history, collected fields, visible objects, the main system
prompt, or tool schemas. Out-of-scope turns return a fixed response without invoking
Gemini 3.6 Flash.

## Run

```bash
PYTHONPATH=src python -m bos_agent.cli
```

Example:

```text
Create a Service Request draft for a leaking kitchen sink in unit 101 at Maple Heights.
```

The terminal prints an `upsert_draft` UI event. Asking to change the title should
produce another `upsert_draft` event with the same draft ID and a newer version.
Nothing is saved or published by the agent.

An unrelated query such as `Who won the hockey game?` should return only:

```text
I can only help with property-management tasks and BuildingOS drafts.
```

The bundled fixture exposes Maple Heights (`BLDG-001`) and Lakeview Residences
(`BLDG-002`) to the demo user.

## Test

Tests use a deterministic model and do not call Gemini:

```bash
PYTHONPATH=src python -m unittest discover -s src/bos_agent/tests -v
```

## Add another draft domain

For an invoice or communication domain:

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
2. `PlaceholderBackend` with authoritative lookup and validation clients.
3. `create_demo_context` with server-authenticated actor, workspace, capabilities,
   visible objects, selected object, and building access.
4. Synthetic unit IDs with stable BuildingOS identity IDs and minimal resident data.
5. `InMemorySaver` with a persistent LangGraph checkpointer.
6. Process-local validation/location receipts with scoped, expiring server receipts.
7. Terminal `ui_events` with the frontend event contract that updates
   `visible_objects`.

The placeholder backend retains only temporary validation and location receipts. It
does not contain APIs for saving or publishing product objects.
