# Service Request Search Implementation Plan

## Purpose

This document expands the search portion of the
[Existing Service Request Search and Comment Plan](service-request-search-comment-plan.md).
It defines where vectors should live, which embedding model to start with, how
tickets should be indexed, how hybrid retrieval should work, and how the Product API
should expose search to the BuildingOS agent.

The search implementation belongs to the Product service. The agent receives one
read-only search tool backed by a Product API client. The agent must never connect
directly to PostgreSQL.

## Recommended decisions

| Decision | Recommendation |
| --- | --- |
| Vector store | Existing Product PostgreSQL database with `pgvector` |
| Ownership | Product service, not the agent application |
| Storage shape | Separate derived search-index table, not the transactional ticket row |
| Initial embedding model | `text-embedding-3-small` |
| Vector dimensions | 1,536 |
| Distance | Cosine distance |
| Initial vector execution | Exact search within authorized active rows |
| ANN index | Add HNSW only after measured latency requires it |
| Lexical search | PostgreSQL full-text search with a GIN index |
| Typo matching | `pg_trgm` for public ticket number, title, building, and unit labels |
| Fusion | Reciprocal Rank Fusion over exact, lexical, trigram, and semantic ranks |
| Search mode exposed to agent | None; Product API always chooses the safe hybrid strategy |
| High-confidence decision | Product API classification calibrated on labeled queries |
| Indexed comments | Excluded from version 1 |
| Indexed PII | Exclude resident names, emails, phone numbers, and attachment contents |

## Why PostgreSQL with pgvector

Use the Product PostgreSQL database as the first vector store. Enable `pgvector` in
the database owned by the Product service and create a derived search table in a
dedicated schema such as `search`.

This is preferable to a separate vector database for the initial implementation
because it keeps:

- ticket lifecycle state and search metadata close together;
- workspace and building filters in the same query boundary;
- backup, recovery, deletion, and auditing under existing Product operations;
- exact, full-text, trigram, and vector retrieval in one database; and
- the agent isolated behind one authenticated Product API.

`pgvector` supports exact and approximate nearest-neighbor search, cosine distance,
HNSW and IVFFlat indexes, and hybrid use with PostgreSQL full-text search. Its
documentation specifically describes combining vector and full-text results with
Reciprocal Rank Fusion or a reranker. See the
[pgvector documentation](https://github.com/pgvector/pgvector).

Do not create the vector table in the agent application database. Do not give the
agent process a Product database connection string. The runtime boundary remains:

```text
Agent tool
    |
    v
Product Search API client
    |
    v
Authenticated Product Search API
    |
    v
PostgreSQL: exact + GIN + trigram + pgvector
```

### When to consider a separate vector service

Revisit this decision only when measured requirements exceed PostgreSQL operations,
for example:

- vector count or query volume makes the Product database miss its latency SLO;
- search requires independent regional replication or scaling;
- HNSW memory and maintenance materially affect transactional workloads; or
- the organization already operates an approved vector platform with equivalent
  tenant isolation, deletion, audit, and disaster-recovery controls.

Do not introduce a second data platform only because semantic search is involved.

## Embedding model recommendation

### Initial model

Start with:

```text
model: text-embedding-3-small
dimensions: 1536
distance: cosine
profile_id: openai-text-embedding-3-small-1536-v1
```

This is the recommended starting point because Service Request documents are short,
hybrid search supplies strong exact and lexical signals, and the smaller model has a
better cost/storage profile. The official OpenAI embeddings guide lists default
dimensions of 1,536 for `text-embedding-3-small` and 3,072 for
`text-embedding-3-large`; it also supports reducing dimensions through the API.
See [OpenAI's vector embeddings guide](https://developers.openai.com/api/docs/guides/embeddings).

The 1,536-dimensional vector also fits pgvector's indexed `vector` type, whose
documented limit is 2,000 dimensions. A default 3,072-dimensional large embedding
would require dimension reduction or a different storage type.

### When to test the large model

Benchmark this challenger only after the first labeled evaluation set exists:

```text
model: text-embedding-3-large
dimensions: 1536
distance: cosine
profile_id: openai-text-embedding-3-large-1536-v1
```

Keeping both profiles at 1,536 dimensions lets them use the same PostgreSQL column
and index shape. Promote the large model only if it materially improves the
business metrics—especially top-five recall and high-confidence precision—enough to
justify its additional embedding cost and latency.

Do not compare models only on a public embedding benchmark. Evaluate them on real
Service Request queries, building names, unit references, maintenance terminology,
typos, and multilingual text expected in BuildingOS.

### Model abstraction

The Product service should own an interface such as:

```python
class EmbeddingProvider(Protocol):
    profile_id: str
    dimensions: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...
```

This permits a later change to another hosted or self-managed model without
changing the Product Search API or agent tool. A model change creates a new profile
and backfill; it must never mix vectors from different models or dimensions in one
ranking index.

### Data governance

Ticket embeddings can encode sensitive meaning even when they cannot be reversed
perfectly. Before sending text to any external embedding provider:

- complete the organization's privacy and residency review;
- use an organization-approved API project and retention configuration;
- exclude resident names, email addresses, phone numbers, access codes, and payment
  information;
- exclude raw attachments and attachment OCR in version 1;
- avoid logging embedding input or output; and
- document deletion and re-embedding behavior.

OpenAI's current data-controls documentation lists the embeddings endpoint and the
supported third-generation embedding models, including regional support details.
Confirm the account's actual controls before production use:
[OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data).

If external processing is not approved, use the same `EmbeddingProvider` interface
with an internally hosted model and rerun the complete retrieval evaluation. Do not
silently switch models while retaining old vectors.

## Search document design

### One document per ticket

Use one embedding per Service Request in version 1. Service Requests are expected to
be short enough that chunking adds complexity without a clear retrieval benefit.

Construct a deterministic document such as:

```text
Service request
Public ticket: SR-1042
Title: Kitchen sink is leaking
Details: Water is leaking from the pipe underneath the kitchen sink.
Category: plumbing
Issue area: kitchen
Building: Maple Heights
Units: 101
```

Include:

- public ticket number;
- title;
- request details;
- category;
- issue area;
- building display name;
- unit display labels; and
- safe predefined group names, if relevant.

Exclude from the embedding:

- internal database IDs;
- workspace and authorization identifiers;
- lifecycle status, which should be a filter rather than semantic content;
- resident or owner identity data;
- emails and phone numbers;
- access instructions or door codes;
- timestamps;
- complete comment history; and
- raw attachment text.

Status, workspace, building ID, and Product version still belong in structured
search-table columns for filtering and freshness checks.

### Deterministic normalization

Implement one versioned function:

```python
build_service_request_search_document(ticket) -> str
```

It should:

- normalize whitespace;
- use canonical labels and stable field order;
- omit missing optional fields rather than writing `None`;
- deduplicate unit and group labels;
- cap each field and the complete document length;
- redact disallowed patterns; and
- return the same output for equivalent ticket state.

Store a SHA-256 hash of the final normalized document. Skip embedding generation
when the content hash and embedding profile have not changed.

## PostgreSQL schema

Create the search table in the Product service migration system. The following is
an illustrative shape, not a migration to add to the agent repository:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE SCHEMA IF NOT EXISTS search;

CREATE TABLE search.service_request_index (
    profile_id             text        NOT NULL,
    ticket_id              uuid        NOT NULL,
    workspace_id           uuid        NOT NULL,
    building_id            uuid        NOT NULL,
    public_id              text        NOT NULL,
    status                 text        NOT NULL,
    is_active              boolean     NOT NULL,
    title                  text        NOT NULL,
    request_details        text        NOT NULL DEFAULT '',
    category               text        NOT NULL DEFAULT '',
    issue_area             text        NOT NULL DEFAULT '',
    building_name          text        NOT NULL DEFAULT '',
    unit_labels            text[]      NOT NULL DEFAULT '{}',
    group_names            text[]      NOT NULL DEFAULT '{}',
    normalized_document    text        NOT NULL,
    text_search            tsvector    NOT NULL,
    embedding              vector(1536),
    content_hash           text        NOT NULL,
    source_version         bigint      NOT NULL,
    source_updated_at      timestamptz NOT NULL,
    embedded_at            timestamptz,
    embedding_error_count  integer     NOT NULL DEFAULT 0,
    last_embedding_error_at timestamptz,
    PRIMARY KEY (profile_id, ticket_id)
);
```

`profile_id` is part of the key so a new model can be backfilled beside the active
profile before traffic switches.

### Structured indexes

Create indexes for mandatory filters and exact matches:

```sql
CREATE INDEX sr_search_scope_idx
    ON search.service_request_index
    (profile_id, workspace_id, is_active, building_id);

CREATE UNIQUE INDEX sr_search_public_id_idx
    ON search.service_request_index
    (profile_id, workspace_id, public_id);

CREATE INDEX sr_search_source_version_idx
    ON search.service_request_index
    (ticket_id, source_version);
```

The Product API must include `profile_id`, `workspace_id`, and `is_active = true` in
every search. Building filters must be intersected with the user's authorized
building IDs.

### Full-text index

Populate `text_search` with weighted fields:

```sql
setweight(to_tsvector('english', coalesce(public_id, '')), 'A') ||
setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
setweight(to_tsvector('english', coalesce(building_name, '')), 'B') ||
setweight(to_tsvector('english', coalesce(array_to_string(unit_labels, ' '), '')), 'B') ||
setweight(to_tsvector('english', coalesce(category, '')), 'C') ||
setweight(to_tsvector('english', coalesce(issue_area, '')), 'C') ||
setweight(to_tsvector('english', coalesce(request_details, '')), 'D')
```

Then create:

```sql
CREATE INDEX sr_search_text_gin_idx
    ON search.service_request_index
    USING GIN (text_search);
```

PostgreSQL documents GIN as the preferred full-text index type. Its weighted
`tsvector` support also lets title and public ID contribute more strongly than the
longer request body. See the official
[PostgreSQL full-text index documentation](https://www.postgresql.org/docs/current/textsearch-indexes.html).

Use `websearch_to_tsquery('english', :query)` for raw user text. PostgreSQL documents
that it accepts web-style unformatted input and does not raise syntax errors for raw
query syntax. See
[Controlling Text Search](https://www.postgresql.org/docs/current/textsearch-controls.html).

### Trigram indexes

Use `pg_trgm` for typo-tolerant matching on short display fields:

```sql
CREATE INDEX sr_search_public_id_trgm_idx
    ON search.service_request_index
    USING GIN (public_id gin_trgm_ops);

CREATE INDEX sr_search_title_trgm_idx
    ON search.service_request_index
    USING GIN (title gin_trgm_ops);

CREATE INDEX sr_search_building_trgm_idx
    ON search.service_request_index
    USING GIN (building_name gin_trgm_ops);
```

Trigram search is a safer fit for misspellings and partial identifiers than
executing arbitrary regular expressions. PostgreSQL provides `pg_trgm` specifically
for text similarity and indexed similar-string search:
[pg_trgm documentation](https://www.postgresql.org/docs/current/pgtrgm.html).

### Vector execution and HNSW

Start with exact cosine search after applying workspace, active-status, and building
filters:

```sql
SELECT ticket_id, embedding <=> :query_embedding AS cosine_distance
FROM search.service_request_index
WHERE profile_id = :profile_id
  AND workspace_id = :workspace_id
  AND is_active = true
  AND building_id = ANY(:permitted_building_ids)
  AND embedding IS NOT NULL
ORDER BY embedding <=> :query_embedding
LIMIT 50;
```

Exact search gives perfect vector recall and is often sufficient when each workspace
has a moderate number of active Service Requests. Benchmark it before adding ANN.

Add HNSW only when exact-search p95 latency exceeds the Product Search API budget at
representative load:

```sql
CREATE INDEX CONCURRENTLY sr_search_embedding_hnsw_idx
    ON search.service_request_index
    USING hnsw (embedding vector_cosine_ops)
    WHERE is_active = true;
```

Prefer HNSW over IVFFlat for this workload because it has a better documented
speed/recall tradeoff and does not require a training step. Start with pgvector's
defaults, then tune using recall measurements rather than intuition.

Approximate indexes apply metadata filtering after scanning candidate vectors. This
can reduce recall in a heavily filtered multi-tenant query. When HNSW is enabled:

- keep the B-tree scope indexes;
- use a partial active-ticket HNSW index;
- enable iterative scans supported by current pgvector;
- benchmark authorized filtered recall against exact search;
- consider hash partitioning by `workspace_id` if the global graph causes poor
  tenant-filtered recall; and
- maintain exact-search evaluation queries as the recall baseline.

Do not force the index in application code. Confirm query plans with
`EXPLAIN (ANALYZE, BUFFERS)` under representative data volume.

## Indexing pipeline

### Event-driven updates

Use the Product service's transactional outbox or existing change-event mechanism.
In the same transaction that changes a Service Request, record a search-index event:

```json
{
  "type": "service_request.search_index_requested",
  "ticketId": "internal-ticket-id",
  "sourceVersion": 42,
  "reason": "created_or_searchable_fields_changed"
}
```

The Product search-index worker then:

1. loads the current ticket using Product-internal repository access;
2. verifies the source version and current lifecycle;
3. builds the normalized, redacted search document;
4. computes its content hash;
5. skips embedding when the hash/profile is already current;
6. batches documents for embedding generation;
7. upserts the search row idempotently;
8. records `embedded_at`; and
9. acknowledges the outbox event.

The indexing worker is Product infrastructure. It does not run in the LangGraph
agent process.

### Fields that trigger reindexing

Reindex when any of these change:

- public ticket number;
- title or request details;
- category or issue area;
- building;
- unit or group membership;
- active/closed state;
- workspace ownership, if supported; or
- any field added to the normalized document in a later profile version.

Do not regenerate the embedding when only a non-indexed field changes. Status and
access changes must still update the structured search row immediately even if the
semantic document hash is unchanged.

### Status and authorization freshness

Search-index updates are eventually consistent, but authorization cannot be.
Before returning results, the Product Search API must recheck the current
authoritative ticket rows or apply an equivalent strongly consistent authorization
filter.

This prevents:

- a newly closed ticket being returned as active;
- a moved ticket being visible through its old building authorization; or
- a deleted/inaccessible ticket leaking through a stale vector row.

### Backfill

Build an idempotent backfill job:

1. page through Service Requests by stable primary key;
2. select active tickets first;
3. build and batch normalized documents;
4. generate embeddings in bounded batches;
5. upsert by `(profile_id, ticket_id)`;
6. checkpoint progress;
7. retry transient failures with exponential backoff;
8. send persistent failures to a review queue; and
9. compare indexed counts and versions to Product source counts.

Create the HNSW index after the initial bulk load when possible. Use concurrent index
creation in production.

### Model migration

Never rewrite all embeddings in place while they serve traffic.

1. Create a new `profile_id`.
2. Backfill it beside the active profile.
3. Build its vector index.
4. Run offline evaluation and shadow production queries.
5. Switch the Product API's active profile through configuration.
6. Monitor quality, latency, and errors.
7. Retain the old profile for a rollback window.
8. Delete it through a controlled cleanup migration.

## Query pipeline

The Product Search API should always execute a safe hybrid pipeline. Do not expose
raw regex or database search modes to the agent.

### Step 1: Validate and normalize

- trim and normalize whitespace;
- enforce a conservative character and token limit;
- reject empty queries;
- normalize common `SR-1042`, `SR 1042`, and numeric ticket-number forms;
- extract building and unit terms only as search features, not authorization; and
- rate-limit by authenticated actor and workspace.

### Step 2: Resolve mandatory scope

Derive from authenticated server context:

- workspace ID;
- actor ID;
- permitted building IDs;
- `service_request.search` capability; and
- active Service Request statuses.

The request body may narrow scope but can never broaden it.

### Step 3: Exact public-ID lookup

When the query contains a recognizable public ticket number, perform an indexed
exact lookup first. A unique, authorized, active exact match is immediately eligible
for `high_confidence_single`.

Still return it through the same sanitized result contract. Never reveal that an
exact ticket exists when it is outside the caller's authorized scope.

### Step 4: Lexical retrieval

Retrieve approximately 50 lexical candidates using:

```sql
websearch_to_tsquery('english', :query)
```

Rank with `ts_rank_cd`, preserving field weights from `text_search`. Add exact token
features for public ID, building name, and unit label.

### Step 5: Trigram retrieval

Retrieve approximately 25 typo candidates from:

- public ID;
- title;
- building name; and
- normalized unit labels.

Apply a minimum similarity threshold selected from evaluation data. Do not search
the full long description with trigram matching unless benchmarks show a need.

### Step 6: Semantic retrieval

Skip semantic retrieval when an exact public-ID match already satisfies the query.
Otherwise:

1. generate one query embedding using the active profile;
2. search authorized active ticket embeddings;
3. retrieve approximately 50 semantic candidates; and
4. record cosine distance and semantic rank.

Use a short-lived in-memory cache keyed by a cryptographic hash of normalized query
text plus embedding profile. Do not log the raw key or query. Keep the cache bounded
and do not make it a correctness dependency.

### Step 7: Reciprocal Rank Fusion

Combine ranks rather than adding raw scores from incompatible systems:

```text
rrf(ticket) =
    exact_weight   / (k + exact_rank)
  + lexical_weight / (k + lexical_rank)
  + trigram_weight / (k + trigram_rank)
  + semantic_weight / (k + semantic_rank)
```

Start with `k = 60` and these provisional weights:

```text
exact public ID: 4.0
lexical:        1.5
trigram:        1.0
semantic:       1.0
```

These are evaluation starting points, not production truth. Tune them using labeled
queries. Add bounded feature boosts for exact building and unit matches. Avoid a
large recency boost: an older ticket can still be the correct target.

### Step 8: Sanitize and return

Return no more than five candidates to the agent. Each result should contain only:

- opaque ticket reference;
- public ticket number;
- title;
- short sanitized summary;
- current active status;
- building display name;
- unit display labels;
- category;
- updated time when useful; and
- a safe, deterministic match explanation.

Do not return embeddings, raw ranking features, authorization fields, internal IDs,
resident data, full comments, or attachment text.

## Confidence classification

Do not classify a ticket as highly matched using a universal raw cosine threshold.
Cosine distributions change with model, document construction, tenant data, and
query type. RRF values are also dependent on candidate set sizes and weights.

### Initial safe policy

For the first rollout:

- unique authorized exact public-ID match: `high_confidence_single`;
- all other results: `ambiguous` unless a calibrated hybrid rule passes; and
- no candidates above the minimum retrieval floor: `no_match`.

After evaluation, a hybrid result may be high confidence only when:

- the top candidate exceeds the calibrated confidence threshold;
- the top-to-second margin exceeds its calibrated threshold;
- lexical/structured features do not conflict with semantic features;
- the candidate is still active and authorized; and
- the rule achieves the required precision on a held-out test set.

Potential classification features include:

- exact public-ID match;
- exact or trigram building match;
- exact unit-label match;
- lexical rank and normalized lexical score;
- trigram similarities;
- cosine similarity;
- RRF rank and score;
- top-to-second margins for each channel;
- number of plausible candidates; and
- query type, such as identifier, location-heavy, or free-text issue.

Start with a transparent rule. A small calibrated classifier can be introduced only
when enough labeled data exists and its outputs can be explained and versioned.

Because a mistaken high-confidence match renders a comment against the wrong
ticket, optimize for high precision rather than coverage. Ambiguous cases are safe:
the agent asks the user to choose in chat.

## Product Search API

### Endpoint

```http
POST /internal/v1/service-requests/search
Authorization: Bearer <server credential or delegated user token>
Content-Type: application/json
```

Recommended request body:

```json
{
  "query": "leaking kitchen sink in unit 101",
  "limit": 5
}
```

Do not expose these as model-controlled inputs:

- workspace ID;
- actor ID;
- permitted building IDs;
- active/closed status filter;
- raw SQL, regex, or `tsquery`;
- embedding profile;
- ranking weights; or
- confidence thresholds.

The server derives them from authentication and configuration.

### Response

```json
{
  "classification": "high_confidence_single",
  "searchReceipt": "srch_opaque_short_lived_token",
  "queryVersion": "sr-search-v1",
  "results": [
    {
      "ticketRef": "ticket_opaque_short_lived_token",
      "displayId": "SR-1042",
      "title": "Kitchen sink is leaking",
      "summary": "Water is leaking underneath the kitchen sink.",
      "status": "open",
      "buildingName": "Maple Heights",
      "unitLabels": ["Unit 101"],
      "category": "Plumbing",
      "updatedAt": "2026-08-14T15:30:00Z",
      "matchReason": "Title, unit, and issue details matched"
    }
  ]
}
```

The search receipt must bind:

- actor;
- workspace;
- query hash;
- result ticket IDs and source versions;
- classification;
- search profile and ranking version; and
- expiry.

It may be a signed opaque token or a server-side record referenced by an opaque ID.
The agent sees only opaque references and safe ticket fields.

### Error contract

Use safe Product API errors that the agent adapter converts to the repository's
`ok/data/error/meta` envelope:

| HTTP | Product code | Meaning |
| --- | --- | --- |
| 400 | `INVALID_SEARCH_QUERY` | Empty or oversized query |
| 401/403 | `SEARCH_NOT_AUTHORIZED` | Capability or authentication missing |
| 429 | `SEARCH_RATE_LIMITED` | Actor/workspace search limit exceeded |
| 503 | `SEMANTIC_SEARCH_UNAVAILABLE` | Embedding provider or vector path unavailable |
| 500 | `SEARCH_FAILED` | Safe unexpected failure |

Do not distinguish inaccessible from nonexistent tickets.

## Agent integration in this repository

Keep the current phase API and database implementations as placeholders, while
adding the final interface boundaries.

### New files

```text
sr-chat-poc/src/bos_agent/domains/service_request/
├── service_request_ticket_schema.py   Search input/result models
└── product_search_api.py               Product Search API protocol + placeholder
```

### Service changes

Add to `PlaceholderServiceRequestService`:

```python
search_active_service_requests(
    context,
    *,
    query: str,
    limit: int,
) -> dict[str, Any]
```

The service should:

- check `service_request.search`;
- call the injected Product Search API adapter;
- normalize upstream failures;
- create/store placeholder opaque search receipts if the Product API does not yet
  provide them; and
- return only safe candidate data.

### Agent tool

Expose only:

```python
search_active_service_request_tickets(
    query: str,
    runtime: Runtime,
    limit: int = 5,
) -> Command
```

Do not expose `search_mode`. The Product API always runs the configured hybrid
strategy and detects exact identifiers itself.

The tool should:

- reject blank or oversized input;
- verify the query is grounded in the user's current request;
- call the service;
- store receipt/candidates in active task state;
- set `awaiting_user_input` for ambiguous results;
- return `no_match`, `ambiguous`, or `high_confidence_single`; and
- never emit a Product mutation.

### Placeholder adapter

Until the real Product API exists, the adapter may search the local Service Request
fixture in memory. The fixture must be loaded by the placeholder API adapter, not by
the tool. Preserve the same request and response schemas so production replacement
requires dependency injection rather than tool changes.

Implement the placeholder ranking deterministically:

1. exact public ticket number;
2. escaped token/substring matches;
3. simple weighted lexical score; and
4. deterministic classification.

Do not pretend that this placeholder is semantic search. Semantic behavior begins
when the Product API, PostgreSQL, and embedding worker are implemented.

## Graceful degradation

If query embedding generation fails:

- continue exact, full-text, and trigram search;
- set `semanticAvailable` to false in internal diagnostics;
- never classify a non-exact result as high confidence solely from a degraded path
  unless the lexical rule has been separately calibrated; and
- return a safe retryable warning only when no useful lexical result exists.

If the search index is stale or unavailable:

- preserve exact public-ID lookup against the authoritative ticket table if safe;
- fail closed on authorization uncertainty;
- avoid returning stale active status; and
- do not fall back to an agent-side fixture or database connection in production.

## Evaluation plan

### Build a labeled query set

Collect at least several hundred representative, privacy-reviewed examples across:

- exact public ticket numbers;
- ticket numbers with spacing or punctuation mistakes;
- issue paraphrases;
- building and unit descriptions;
- common maintenance synonyms;
- spelling mistakes;
- multiple tickets with similar issues;
- short follow-up phrasing;
- no-match queries;
- closed-ticket queries; and
- supported languages used by customers.

Each example should label:

- correct ticket or `no_match`;
- all acceptable relevant tickets;
- whether automatic high-confidence selection is safe; and
- important structured clues such as building and unit.

Split by ticket and building so near-duplicate records do not leak between tuning
and held-out evaluation sets.

### Metrics

Track:

- Recall@1 and Recall@5;
- Mean Reciprocal Rank at 5;
- no-match precision and recall;
- high-confidence precision;
- high-confidence coverage;
- wrong-ticket auto-selection rate;
- ambiguous-choice rate;
- p50, p95, and p99 API latency;
- embedding provider latency and error rate; and
- exact, lexical, semantic, and fused contribution rates.

The primary release gate is high-confidence precision. A useful starting goal is at
least 99.5% precision on the held-out set, with zero known authorization leaks. If
that is not achieved, keep all non-exact searches ambiguous and require chat
selection.

### Experiments

Run these offline comparisons:

1. exact + full-text only;
2. exact + full-text + trigram;
3. semantic only with `text-embedding-3-small`;
4. hybrid small model;
5. hybrid `text-embedding-3-large` reduced to 1,536 dimensions;
6. alternative RRF weights;
7. exact vector versus HNSW filtered recall; and
8. document variants with and without category, building, and unit labels.

Adopt the simplest configuration that meets quality and latency requirements.

## Testing plan

### Product service tests

- Search always enforces workspace, building, capability, and active-status filters.
- Exact public-ID lookup cannot enumerate inaccessible tickets.
- Raw query input cannot become SQL, regex, or `tsquery` syntax.
- Full-text, trigram, semantic, and RRF ranking are deterministic for fixtures.
- Stale index rows are rejected by authoritative revalidation.
- Closed and deleted tickets disappear safely.
- Content hashes prevent unnecessary re-embedding.
- Outbox processing is idempotent and version ordered.
- Embedding retries and dead-letter handling work.
- Model profiles do not mix vectors.
- Backfill can resume from a checkpoint.

### Retrieval quality tests

- Public ID, title, issue details, building, and unit queries retrieve expected
  tickets.
- Similar tickets remain ambiguous.
- Typographical errors retrieve candidates without arbitrary regex.
- Queries containing resident data do not cause resident data to be returned.
- High-confidence thresholds pass held-out precision gates.
- HNSW results meet the required recall relative to exact search.

### Agent boundary tests

- The agent tool calls only the Product Search API adapter.
- The tool has no database or embedding credentials.
- The model cannot set workspace, building authorization, status, ranking, or search
  mode.
- Only safe result fields reach the model.
- Ambiguous results set `awaiting_user_input` and ask the user to choose.
- A high-confidence single result may proceed to combined ticket/comment review.
- No search path can submit or update a ticket.

## Observability

Emit structured, privacy-safe metrics and traces:

- `search_requests_total` by classification and query type;
- `search_latency_ms` by exact, lexical, semantic, and total phase;
- `search_results_count`;
- `search_no_match_rate`;
- `search_high_confidence_rate`;
- `search_user_overrode_top_result_rate`;
- `search_semantic_fallback_rate`;
- `search_index_lag_seconds`;
- `search_embedding_failures_total`;
- `search_embedding_tokens_total`;
- `search_index_rows` by profile and active state; and
- exact-versus-HNSW sampled recall.

Do not log raw queries, normalized ticket documents, embeddings, resident data, or
comment text by default. Use request IDs and irreversible query hashes for safe
correlation when approved.

## Capacity notes

A 1,536-dimensional pgvector single-precision vector uses approximately
`4 * dimensions + 8` bytes before row and index overhead, or about 6.15 KB per
ticket. One million vectors therefore require roughly 6.15 GB for raw vector values
before HNSW and PostgreSQL overhead. This makes active-ticket-only indexing and
measured ANN adoption important at larger scale.

Measure:

- active ticket count per workspace;
- total indexed ticket count;
- index size and memory residency;
- write/update rate;
- semantic queries per second;
- exact vector scan latency by tenant size; and
- HNSW maintenance and vacuum behavior.

Use those measurements rather than a fixed ticket-count threshold to decide when to
partition or add a dedicated vector service.

## Implementation phases

### Phase 1: Search contract and placeholder

1. Define ticket summary, classification, and receipt schemas.
2. Add the Product Search API protocol and deterministic placeholder adapter.
3. Add `service_request.search` to demo runtime context.
4. Add the read-only agent search tool.
5. Implement active-task state for ambiguous candidates.
6. Add graph and tool-boundary tests.

### Phase 2: Product lexical search

1. Create the Product search schema and structured indexes.
2. Build the normalized document function.
3. Implement exact public-ID, full-text, and trigram retrieval.
4. Add authenticated Product Search API enforcement.
5. Add the outbox and backfill pipeline without embeddings.
6. Establish the first labeled query set and baseline metrics.

### Phase 3: Semantic search

1. Implement the embedding provider using `text-embedding-3-small` at 1,536
   dimensions.
2. Add content hashing and batch embedding generation.
3. Backfill active tickets.
4. Add exact cosine retrieval.
5. Implement RRF and safe degradation.
6. Evaluate hybrid search against the lexical baseline.

### Phase 4: Confidence and agent rollout

1. Calibrate `high_confidence_single` on held-out data.
2. Initially enable high confidence for exact public-ID matches only.
3. Shadow-evaluate hybrid confidence without changing UX.
4. Enable calibrated hybrid high-confidence matching behind a feature flag.
5. Measure user overrides and wrong-target incidents.

### Phase 5: Performance optimization

1. Load-test exact vector search at production-like tenant sizes.
2. Add HNSW only if the latency SLO is missed.
3. Tune `ef_search` and iterative scanning against exact recall.
4. Consider workspace-based partitioning if filtered ANN recall is poor.
5. Benchmark the reduced-dimension large model only if quality remains insufficient.

## Acceptance criteria

- The agent has no PostgreSQL or embedding-provider credentials.
- All ticket search goes through one authenticated Product Search API.
- The Product service stores vectors in a separate pgvector-backed search table.
- Version 1 uses `text-embedding-3-small` with 1,536 dimensions unless evaluation
  proves another profile is better.
- Exact, full-text, trigram, and semantic retrieval are fused deterministically.
- Workspace, building, capability, and active-status filters are always enforced.
- Raw model-generated regex or SQL is impossible.
- A unique public ticket-number match can be high confidence.
- Semantic/hybrid high confidence is disabled until calibrated on held-out queries.
- Ambiguous results are returned for chat-based user selection.
- Returned results contain only safe ticket summaries and opaque references.
- Indexing is idempotent, observable, resumable, and model-versioned.
- Search can degrade to exact/lexical retrieval without silently selecting a
  semantic result.
- The architecture supports model backfill and rollback without tool-contract
  changes.
