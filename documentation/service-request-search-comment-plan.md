# Existing Service Request Search and Comment Plan

## Goal

Add a Service Request capability that lets the BuildingOS agent:

1. search for existing active Service Request tickets from a user's natural-language query;
2. ask the user to choose in chat when the result is ambiguous or contains multiple plausible tickets;
3. immediately prepare a combined ticket-and-comment review when one ticket is a high-confidence match; and
4. let the user review, edit, and submit the comment through the application UI.

The agent may search and prepare a reviewable comment draft. It cannot submit a
comment or otherwise update a persisted Service Request. Only the authenticated
application backend may call the Product comment API after the user clicks Submit.

For the current phase, the Product APIs, PostgreSQL access, and UI are placeholders.
Their contracts and security boundaries should be implemented now so that the
placeholders can later be replaced without changing the agent workflow.

## Product boundary

```text
User request
    |
    v
Agent search tool
    |
    v
Placeholder Product Search API client
    |
    +-- no match --------------------> ask user to refine the query in chat
    |
    +-- ambiguous/multiple matches --> ask user to choose a ticket in chat
    |                                      |
    |                                      v
    |                                 confirmed candidate
    |                                      |
    +-- high-confidence single match ------+
                                           |
                                           v
                             ticket + comment review event
                                           |
                                           v
                              Placeholder application UI
                                           |
                                    user edits/reviews
                                           |
                                    user clicks Submit
                                           |
                                           v
                              Application backend route
                                           |
                                           v
                             Placeholder Product Comment API
```

The eventual database boundary is:

```text
Agent -> application service -> Product API -> PostgreSQL
```

Neither the model-facing tool nor the agent application may connect directly to
PostgreSQL or execute SQL. PostgreSQL credentials, queries, indexes, and connection
pools belong exclusively to the future Product API implementation.

## Current-phase placeholder scope

Implement or document the following boundaries, but leave their production
integrations as placeholders:

- **Product Search API:** typed client interface and deterministic placeholder
  responses; no real HTTP request is required yet.
- **PostgreSQL:** repository interface and proposed schema/index notes only; no
  PostgreSQL driver, connection, migration, or SQL execution is required yet.
- **Product Comment API:** backend-only client interface and placeholder response;
  it must not be registered as an agent tool.
- **UI:** define UI event payloads and backend route contracts; a complete visual
  implementation is deferred.

The placeholder search implementation may use fixture data behind the Product API
adapter for local development. The agent tool must not read the fixture directly.
This preserves the future API-only database access boundary.

## Supported operations and capabilities

Extend the Service Request domain with these operations:

- `search_active_ticket`
- `comment_existing_ticket`

Use separate capabilities:

- `service_request.search` — allows the read-only search tool;
- `service_request.prepare_comment` — allows the agent to prepare a UI comment
  review; and
- `service_request.add_comment` — allows the authenticated application backend to
  submit the final comment.

The agent runtime receives the first two capabilities. The final capability is
checked only by the application backend submission path.

## Search behavior

### Agent tool

Add a model-facing tool with a narrow contract:

```python
search_active_service_request_tickets(
    query: str,
    search_mode: Literal["auto", "exact", "semantic", "hybrid"] = "auto",
    limit: int = 5,
)
```

The tool must:

- require `service_request.search`;
- reject an empty or oversized query;
- use the trusted actor, workspace, and permitted-building context;
- search active tickets only;
- call the Product Search API adapter rather than a database or fixture;
- limit and sanitize returned ticket fields;
- store an opaque search receipt and candidate references in task state; and
- never reveal raw PostgreSQL IDs or inaccessible ticket existence.

### Search modes

The future Product API should support a hybrid strategy:

1. recognize and strongly boost an exact public ticket number;
2. perform safe lexical matching over approved fields;
3. perform semantic vector search;
4. combine rankings using a weighted score or reciprocal-rank fusion; and
5. apply workspace, building-access, and active-status filters before returning
   results.

Do not accept arbitrary model-generated regular expressions. If regex matching is
later implemented, the Product API must construct escaped, bounded patterns from
query tokens and enforce query-length, execution-time, and result limits.

Suggested searchable fields are:

- public ticket number;
- title and request details;
- building and unit display values;
- category and issue area; and
- existing comment text only when the authenticated user's permissions allow it.

### Match classification

The Product Search API adapter, not the language model, classifies the result:

- `high_confidence_single`
- `ambiguous`
- `no_match`

A result may be `high_confidence_single` when it is a unique authorized exact public
ticket-number match, or when a calibrated hybrid rule passes both its confidence
and top-to-second margin requirements. Do not use a universal raw cosine threshold:
score distributions change with the embedding model, indexed document, tenant data,
and query type. Production rules must be tuned on a held-out set of representative
Service Request queries. A single low-confidence result is still ambiguous.

The database schema, embedding choice, indexing pipeline, hybrid ranking, confidence
calibration, and rollout are specified in the
[Service Request Search Implementation Plan](service-request-search-implementation-plan.md).

### Placeholder Product Search API contract

Future endpoint:

```http
POST /internal/v1/service-requests/search
Authorization: Bearer <server-credential>
```

Proposed request:

```json
{
  "query": "leaking kitchen sink in unit 101",
  "mode": "hybrid",
  "statuses": ["open", "in_progress"],
  "limit": 5
}
```

The future Product API must derive or independently enforce the actor, workspace,
building access, and active-status rules. These values must not be accepted from
model-controlled tool arguments.

Proposed response:

```json
{
  "classification": "high_confidence_single",
  "searchReceipt": "srch_opaque_token",
  "results": [
    {
      "ticketRef": "opaque_result_token",
      "displayId": "SR-1042",
      "title": "Kitchen sink is leaking",
      "summary": "Water is leaking from the pipe underneath the kitchen sink.",
      "status": "open",
      "buildingName": "Maple Heights",
      "unitLabel": "Unit 101",
      "category": "Plumbing",
      "updatedAt": "2026-08-14T15:30:00Z",
      "score": 0.94,
      "matchReason": "Title, details, and unit matched"
    }
  ]
}
```

Use short-lived opaque ticket references bound to the actor, workspace, search, and
ticket. Do not return a raw PostgreSQL primary key to the model.

## Agent decision flow

After calling the search tool, the agent follows these rules.

### No match

Ask one concise question requesting more identifying information, such as a public
ticket number, building, unit, title, or issue description.

### Ambiguous or multiple matches

Summarize the candidates in chat using safe display values:

> I found two possible active requests:
>
> 1. SR-1042 — Kitchen sink is leaking — Maple Heights, Unit 101
> 2. SR-1098 — Water under kitchen cabinet — Maple Heights, Unit 101
>
> Which request should I use?

The user may answer with a public ticket number, title, or another unambiguous
description. Resolve that answer only against candidates stored for the current
search receipt. Do not perform a global lookup using a model-supplied internal ID.

### One high-confidence match

Do not ask for separate ticket confirmation in chat. Prepare the comment and emit a
combined ticket-and-comment review event. Reviewing and submitting this UI object is
the user's confirmation of both the ticket and final comment text.

If the user's request did not include enough information to draft the comment, ask
for the comment content before emitting the review event.

## Comment review draft

Add a model-facing preparation tool:

```python
prepare_service_request_comment_draft(
    ticket_ref: str,
    comment_body: str,
)
```

The tool must:

- require `service_request.prepare_comment`;
- accept only the high-confidence result or the candidate confirmed in the current
  chat task;
- verify the opaque reference against server-owned search state;
- validate that the body is non-empty and within the configured length limit;
- create only a temporary, UI-owned review object;
- emit a `review_service_request_comment` UI event; and
- never call the Product Comment API.

Proposed UI event:

```json
{
  "type": "review_service_request_comment",
  "domain": "service_request",
  "review": {
    "reviewId": "comment_review_opaque_token",
    "ticket": {
      "ticketRef": "opaque_confirmed_ref",
      "displayId": "SR-1042",
      "title": "Kitchen sink is leaking",
      "summary": "Water is leaking underneath the kitchen sink.",
      "status": "open",
      "buildingName": "Maple Heights",
      "unitLabel": "Unit 101"
    },
    "comment": {
      "body": "The plumber is scheduled to attend tomorrow between 9:00 and 11:00."
    },
    "lifecycle": "ui_review"
  }
}
```

The review ID must resolve to server-owned state containing the authenticated actor,
workspace, conversation, target ticket, original search receipt, draft body, and
expiry. The browser must not be able to change the target ticket by editing a
request payload.

## Placeholder UI behavior

The current phase needs only the UI contract. A later UI implementation should
render:

- public ticket number, title, summary, status, building, and unit;
- an editable comment textarea;
- Cancel; and
- Submit Comment.

Clicking Submit is the explicit user confirmation. The submitted textarea content,
including any user edits, is authoritative. Disable the button while submitting and
prevent repeated clicks from creating duplicate comments.

## Backend-only comment submission

There must be no `submit_service_request_comment` agent tool.

Reserve an application backend route:

```http
POST /api/service-request-comments
```

Proposed request:

```json
{
  "reviewId": "comment_review_opaque_token",
  "body": "Final text after any user edits"
}
```

The backend must:

1. authenticate the user;
2. load the target ticket from server-owned review state;
3. require `service_request.add_comment`;
4. verify actor, workspace, conversation, expiry, and ticket access;
5. validate the final comment body;
6. confirm that the ticket is still active;
7. generate an idempotency key;
8. call the Product Comment API adapter; and
9. return a safe success or failure response to the UI.

Future Product endpoint:

```http
POST /internal/v1/service-requests/{ticketId}/comments
Authorization: Bearer <server-credential>
Idempotency-Key: <generated-key>
```

The Product Comment API client must be owned by the application backend. Do not
attach it to `AgentRuntimeContext.backend` or otherwise make it reachable from an
agent tool.

Return a conflict when the ticket has closed or changed incompatibly. Never silently
post a comment to a stale or substituted target.

## PostgreSQL placeholder design

PostgreSQL integration is deferred. The future Product API will own:

- connection pooling and credentials;
- schema migrations;
- workspace and building authorization filters;
- active-status filtering;
- full-text or trigram search indexes;
- vector embeddings and vector indexes, if semantic search is enabled;
- comment insertion transactions;
- idempotency records; and
- audit records.

The agent repository should contain only a Product API client interface. It should
not contain PostgreSQL connection strings, ORM models, raw SQL, or database drivers
for this feature.

## Agent state changes

Use the existing generic active-task state with:

- `domain`: `service_request`
- `operation`: `comment_existing_ticket`
- `status`: `awaiting_user_input` while resolving ambiguity
- `status`: `ready_for_review` after emitting the combined review
- `resolved_refs`: opaque search and ticket references
- `collected_fields`: the proposed comment text when it must survive a clarification
- `target`: the selected Service Request reference
- `artifact.kind`: `comment_draft`

Extend `TaskArtifact.kind` to support `comment_draft`. Do not place full ticket
records or raw database IDs in checkpointed state.

## Code changes

### Service Request domain

- Add ticket-search and comment-review Pydantic schemas.
- Add a read-only Product Search API protocol and placeholder adapter.
- Add `search_active_service_request_tickets`.
- Add `prepare_service_request_comment_draft`.
- Register both tools in the Service Request domain.
- Update the domain prompt with the confidence and ambiguity flow.

### Shared state and runtime

- Extend `TaskArtifact.kind` with `comment_draft`.
- Add search and preparation capabilities to the demo runtime.
- Keep submission capability outside the agent tool path.

### Application backend placeholders

- Add a server-owned search/review receipt store with expiry.
- Reserve the comment-submission route.
- Add a backend-only Product Comment API protocol and placeholder adapter.
- Keep Product API credentials and target ticket resolution server-side.

### UI placeholders

- Document handling for `review_service_request_comment`.
- Reserve the ticket review, editable comment, Cancel, and Submit controls.
- Defer complete styling and interaction implementation.

## Testing plan

### Search boundary

- The tool calls the Product Search API adapter and never accesses a fixture or
  PostgreSQL directly.
- Only active and authorized tickets are returned.
- Exact, semantic, hybrid, no-match, high-confidence, and ambiguous cases work.
- Arbitrary regex and oversized queries are rejected.
- Inaccessible and nonexistent tickets produce indistinguishable safe failures.

### Selection and drafting

- Multiple or ambiguous results require a user choice in chat.
- A high-confidence single result proceeds directly to UI review.
- A low-confidence single result is treated as ambiguous.
- Candidate resolution is limited to the current search receipt.
- Comment preparation refuses an unknown, expired, or substituted ticket reference.
- Ticket content is treated as untrusted data and cannot inject agent instructions.

### Write boundary

- The agent registry contains no comment-submission tool.
- Preparing a review never invokes the Product Comment API adapter.
- Only the backend submission route can invoke the comment API adapter.
- The backend uses the server-owned target rather than a browser-supplied ticket ID.
- The final edited UI text is submitted.
- Idempotency prevents duplicate comments.
- Closed, stale, unauthorized, and expired targets fail safely.

## Recommended implementation order

1. Add schemas, capabilities, and placeholder Product Search API interface.
2. Add deterministic fixture-backed placeholder search behind that interface.
3. Implement the search tool and result classification flow.
4. Implement chat-based candidate resolution for ambiguous results.
5. Implement the comment-review preparation tool and UI event contract.
6. Add server-owned opaque search and review receipts.
7. Reserve the backend-only comment route and placeholder comment API client.
8. Add unit, graph, authorization, and boundary tests.
9. Later replace the search placeholder with the Product Search API.
10. Later implement PostgreSQL search inside the Product service.
11. Later implement the review UI and connect Submit to the backend route.

## Acceptance criteria for the placeholder phase

- The agent can search deterministic placeholder ticket data through an API adapter.
- The agent never reads Product data or a fixture directly.
- Multiple or ambiguous matches are resolved by the user in chat.
- One high-confidence match produces a combined ticket-and-comment review event.
- The agent cannot submit the comment.
- The backend-only submission and Product Comment API contracts are documented and
  isolated from agent tools.
- No PostgreSQL connection or SQL exists in the agent application.
- The API, PostgreSQL, and complete UI integrations remain clearly marked as future
  replacements.
