# BuildingOS LangGraph Agent POC

This project contains the first implementation of the BuildingOS property-operations
agent. It uses a LangGraph tool-calling loop with Gemini 3.6 Flash and currently
supports:

- property-management writing and advice;
- multi-turn Service Request proposal collection;
- location resolution for building, single-unit, and multi-unit requests;
- proposal validation and review;
- confirmed creation of a Service Request draft; and
- exact-ID edits to an existing Service Request.

Communication, invoice, search, delete, and publish commands are intentionally not
implemented.

## Architecture

The graph is deliberately small:

```text
user turn -> prepare turn -> Gemini agent -> tool(s) -> Gemini agent -> response
                                      ^          |
                                      +----------+
```

The system prompt owns workflow policy and decision logic. Tools own trusted data,
authorization, validation, concurrency, and mutations. Model-visible IDs are never
accepted as authorization evidence.

Active-task state is retained because tool calling alone does not provide reliable
cross-turn task continuity. It records only the current task, collected and missing
fields, the last question, proposal/target references, and a revision. It is not an
authorization source and is unnecessary for a completed one-turn answer.

Key files:

- `src/bos_agent/graph.py` — LangGraph assembly and Gemini configuration
- `src/bos_agent/prompt.py` — agent workflow and safety prompt
- `src/bos_agent/tools.py` — bounded model-callable tools
- `src/bos_agent/backend.py` — in-memory placeholder backend
- `src/bos_agent/schemas.py` — typed graph state and trusted runtime context
- `src/bos_agent/runtime.py` — placeholder authenticated context
- `src/bos_agent/cli.py` — local terminal entrypoint

## Tool boundaries

| Tool | Boundary |
| --- | --- |
| `get_service_request_requirements` | Read the current writable fields and rules; no object access or mutation. |
| `resolve_service_location` | Resolve accessible building/unit references; no Service Request mutation. |
| `validate_service_request_proposal` | Validate and canonicalize input; no persistence. |
| `read_service_request_proposal` | Read one exact authorized proposal; no search. |
| `upsert_service_request_proposal` | Save a review proposal only; never creates a Service Request. |
| `create_service_request` | Create a draft from the current proposal only after explicit confirmation. |
| `read_service_request` | Read one exact authorized Service Request; no search. |
| `update_service_request` | Apply an allowlisted patch with an expected version; no create/delete/publish. |
| `transition_active_task` | Update conversational continuity state only; no product object mutation. |

Tool results use a stable `ok/data/error/meta` envelope. Expected failures include a
machine-readable code plus a safe natural-language message and suggested action.
Mutation tools recheck authorization, use idempotency keys, and apply optimistic
version checks.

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
is `gemini-3.6-flash` and can be changed with `GEMINI_MODEL`. Thinking defaults to
`medium`; set `GEMINI_THINKING_LEVEL` to `minimal`, `low`, `medium`, or `high` to
trade latency and cost for reasoning depth.

## Run

```bash
PYTHONPATH=src python -m bos_agent.cli
```

The bundled fixture supports `Maple Heights` (`BLDG-001`) and
`Lakeview Residences` (`BLDG-002`) for the demo user. For example:

```text
Create a service request for a leaking kitchen sink in unit 101 at Maple Heights.
```

The agent should produce a review proposal first. A later explicit confirmation,
such as `Yes, create it`, permits creation of the persisted draft.

## Test

Tests use a deterministic fake chat model and do not call Gemini:

```bash
PYTHONPATH=src python -m unittest discover -s src/bos_agent/tests -v
```

## Placeholders to replace

Before production use, replace the following static adapters:

1. `SERVICE_REQUEST_REQUIREMENTS` in `backend.py` with the authoritative Service
   Request schema/requirements API.
2. `PlaceholderBackend` with BuildingOS repositories or API clients. Keep the tool
   boundaries and result envelope stable.
3. `create_demo_context` in `runtime.py` with server-authenticated actor, workspace,
   conversation, capabilities, visible objects, and selected-object context.
4. Synthetic unit identity IDs with stable BuildingOS unit/resident IDs. The agent
   should receive only the minimum resident information required.
5. The local confirmation check with an authoritative UI/server confirmation event
   bound to the exact proposal ID and version.
6. `InMemorySaver` with a persistent LangGraph checkpointer. Keep conversation IDs
   mapped to LangGraph `thread_id` values.
7. In-memory idempotency, validation receipts, proposal storage, and tenancy metadata
   with durable, expiring server-side records.

The current backend is process-local and intended only for development. Restarting
the CLI clears proposals, newly created Service Requests, receipts, and active-task
checkpoints.
