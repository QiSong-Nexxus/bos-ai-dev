# Naming Guide Draft

This document explains the intended meaning of the main names used in the codebase. It is a draft and should be revised as the product language becomes more precise.

## Core Concepts

### Service request

A service request is the business object the user ultimately wants to create.

In conversation, users may say "request", "SR", "service request", or "ticket". In code, prefer `service_request` when referring to the real business object.

At the current implementation stage, the backend mostly works with drafts rather than saved service requests.

### Draft

A draft is an in-progress service request owned by Python.

The draft is the authoritative state while the user is creating or editing a not-yet-published service request. It may be changed by chat commands or by direct UI edits.

Use `draft` or `current_draft` for this state.

Do not call this a `request` in code when the object has not been submitted or persisted as a real service request yet.

### Current draft

`current_draft` means the active draft for the current user/session/conversation.

This value is authoritative when passed to Dify. Dify may use conversation memory to understand references like "it" or "that request", but it must not use old memory to overwrite fields in `current_draft`.

### Changes

`changes` is a partial patch returned by Dify(LLM).

It should contain only the fields the user explicitly wants to set or change in the current message.

Example:

```json
{
  "priority": "urgent"
}
```

`changes` should not include unchanged fields from the draft.

### Message

`message` is the natural-language response Dify returns for the user to see in chat.

It should be conversational and brief. Python may display it, but Python should not use it for business mutations.

### Command

`command` is the machine-readable instruction Dify returns for Python to execute.

The current command operations are:

- `create_draft`
- `update_current_draft`

Python should parse and validate `command` before mutating draft state.

## Operations

### create_draft

Use `create_draft` when the user wants to start a new service request draft.

This operation creates the Python-owned draft that represents an in-progress service request. It does not create or submit a saved service request.

Example:

```json
{
  "operation": "create_draft",
  "changes": {
    "type": "plumbing",
    "unit": "1205"
  }
}
```

### update_current_draft

Use `update_current_draft` when the user wants to modify the active draft.

This should only be used when Python already has a current draft. If no current draft exists, Python should reject the operation or ask for clarification.

Example:

```json
{
  "operation": "update_current_draft",
  "changes": {
    "priority": "urgent"
  }
}
```

## Component Names

### Dify

Dify is the conversational interpreter.

Its job is to:

- understand the user's message
- resolve conversational references
- choose one supported operation
- extract explicit field changes
- return structured JSON

Dify should not:

- own business state
- validate permissions
- write to the database
- decide whether a user is allowed to edit something
- regenerate unchanged draft fields

### Python backend

The Python backend owns business truth.

Its job is to:

- store and load draft state
- pass authoritative context into Dify
- parse Dify commands
- validate fields
- check permissions
- apply mutations
- return updated state to the UI

### Orchestrator

The orchestrator routes a parsed Dify command to the correct backend action.

It should know which operation is being performed and which state object is active, but it should delegate specific business actions to capability/service functions.

### Capability

A capability is a backend action that performs one business operation, such as creating a draft or updating the current draft.

Capability functions should validate permissions and changes before mutating state.

### Repository

A repository stores and retrieves domain objects.

The current implementation uses an in-memory draft repository. Future implementations may replace this with a real database or external service adapter.

## Current Naming Preference

Prefer these names:

- `current_draft` for the active Python-owned draft
- `create_draft` for starting a new service request draft
- `update_current_draft` for patching the active draft
- `changes` for partial user-requested updates
- `ServiceRequestDraft` for the draft model
- `TurnContext` for per-turn user/session context

Avoid these names for draft-only logic:

- `create_request`, because it does not make the draft boundary explicit
- `update_current_request`, because it implies a saved request rather than a draft
- `request_state`, unless it clearly refers to saved service request state
- `full_request`, when only a partial draft exists

## Open Questions

- What should the submitted, persisted service request be called?
- Should the product call the object an SR, service request, ticket, card, or maintenance request?
- When a draft is submitted, what model name should represent the persisted object?
- Should UI cards and service requests be separate domain objects or two views of the same object?
