# BuildingOS Agent Documentation

This directory contains the current architecture documentation and implementation
plans for the BuildingOS draft agent.

## Current documents

### [Service Request Draft Create and Edit Structure](service-request-create-edit-structure.md)

Describes the implemented Service Request UI-draft capability, including:

- the shared LangGraph and domain registry;
- trusted runtime and active-task state;
- Service Request requirements and tools;
- location, group, building-confirmation, and resident resolution;
- draft validation and scoped receipts;
- versioned create and typed edit flows;
- the placeholder UI Draft API and `upsert_draft` event;
- authorization and safety boundaries; and
- current tests and production replacements.

This is the canonical reference for behavior that exists in the repository today.

### [Existing Service Request Search and Comment Plan](service-request-search-comment-plan.md)

Describes the planned capability for searching active Product Service Requests and
preparing a comment for user review. It defines:

- exact, semantic, and hybrid search behavior;
- high-confidence and ambiguous-result flows;
- chat-based candidate selection;
- combined ticket-and-comment review events;
- the backend-only comment submission boundary; and
- placeholder contracts for Product APIs, PostgreSQL, and UI work.

This document is a forward-looking implementation plan. The capability is not yet
implemented.

### [Service Request Search Implementation Plan](service-request-search-implementation-plan.md)

Provides the detailed Product-search design, including:

- PostgreSQL and pgvector placement;
- embedding model and dimension recommendations;
- search-table and index design;
- event-driven embedding and backfill pipelines;
- exact, full-text, trigram, semantic, and hybrid ranking;
- confidence calibration and retrieval evaluation;
- agent/Product API integration boundaries; and
- rollout, observability, capacity, and failure handling.

This is the canonical technical plan for implementing the search portion of the
existing-ticket workflow.

### [Invoice Draft Create and Edit Integration Plan](invoice-create-edit-integration-plan.md)

Defines the planned Invoice capability for:

- creating a reviewable UI draft from one uploaded invoice PDF;
- refactoring the existing invoice parser behind a typed extraction service;
- applying typed, version-checked edits to the current Invoice draft;
- generalizing attachment and UI-draft boundaries for multiple domains; and
- preserving the rule that the agent cannot save, submit, approve, pay, or delete an
  Invoice.

The local POC create/edit scope is implemented. Durable services, asynchronous
extraction, and Product persistence remain deferred.

### [Invoice Draft Create and Edit Structure](invoice-create-edit-structure.md)

Describes the implemented Invoice domain, including trusted attachment storage,
dedicated Qwen extraction, scoped receipts, code-derived schema and Ontario HST
review validation, typed line-item edits, shared UI draft storage, UI rendering,
security boundaries, and test coverage.

## Shared product boundary

The current and planned capabilities follow the same rule:

```text
Agent tools may read authoritative context and prepare reviewable UI artifacts.

Only the authenticated application UI and backend may perform final Product
mutations such as saving, publishing, or submitting a comment.
```

Model-facing tools must not receive database credentials, connect directly to
PostgreSQL, or expose unrestricted Product mutation APIs.

## Documentation maintenance

When behavior changes:

1. update the implemented-structure document in the same change as the code;
2. move completed items from the search/comment plan into the implemented document;
3. distinguish clearly between implemented behavior and future placeholders;
4. use the exact tool, capability, event, and state names present in code; and
5. remove superseded design documents rather than maintaining conflicting versions.

## Removed legacy documents

The following documents were removed because they described an earlier, abandoned
Dify-based terminal POC and conflicted with the current LangGraph/OpenRouter
architecture:

- `agent_plan.md`
- `name.md`
- `new-sr-local-poc-prd.md`
- `plan.md`

Their relevant product-boundary and extensibility concepts are represented in the
two current documents above.
