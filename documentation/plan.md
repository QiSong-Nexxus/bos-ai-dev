# New SR Local Terminal POC Implementation Plan

Source PRD: `documentation/new-sr-local-poc-prd.md`

## Objective

Build a local terminal-only Python proof of concept for creating a new Service Request (SR) through a Dify Chatflow or Workflow app. The app accepts terminal chat input, sends it to Dify, validates strict JSON output, creates a local proposed SR card, persists all state as JSON files, displays the card in the terminal, and optionally publishes it to a mock SR JSON file.

## Non-Goals

- No browser UI.
- No database.
- No real GraphQL calls.
- No real authentication.
- No direct OpenRouter calls from the local app.
- No streaming responses.
- No multi-user support.
- No edit-current-card or update-existing-SR flow implementation.

## Phase 1: Python Project Scaffold

- [x] Create `sr-chat-poc/` project directory.
- [x] Add `README.md` with setup and run instructions.
- [x] Add `requirements.txt` with initial dependencies:
  - `requests`
  - `python-dotenv`
- [x] Add `.env.example` with:
  - `DIFY_API_BASE_URL=https://api.dify.ai/v1`
  - `DIFY_API_KEY=your_dify_app_api_key`
  - `DIFY_USER_ID=local-pm-user`
  - `AI_PROVIDER=dify`
- [x] Add `main.py` as an optional convenience entrypoint.
- [x] Create package root `sr_chat_poc/__init__.py`.
- [x] Add `.gitignore` entries for:
  - `.venv/`
  - `.env`
  - `__pycache__/`
  - `.pytest_cache/`
  - optionally generated `data/` files if they should not be committed.

## Phase 2: Domain Types

- [ ] Create `sr_chat_poc/domain/types.py`.
- [ ] Use a simplified mock SR draft schema for the POC; do not import the full real product SR schema in this phase.
- [ ] Define shared type aliases or dataclasses for:
  - `MessageType`
  - `Priority`
  - `ChatMessage`
  - `ChatSession`
  - `ProposedSRCard`
  - `ProposedCardSession`
  - `MockServiceRequest`
  - `CardVersion`
- [ ] Ensure `MessageType` supports:
  - `new_sr`
  - `edit_current_card`
  - `update_existing_sr`
  - `unknown`
- [ ] Ensure valid priorities are exactly:
  - `low`
  - `medium`
  - `high`
  - `urgent`
- [ ] Keep JSON serialization straightforward by using dictionaries or dataclasses converted with `asdict`.

## Phase 3: Utilities

- [ ] Create `sr_chat_poc/utils/ids.py`.
- [ ] Implement simple ID helpers for:
  - chat sessions
  - messages
  - proposed cards
  - card versions
  - mock SRs
- [ ] Create `sr_chat_poc/utils/format.py`.
- [ ] Implement terminal formatting helpers for:
  - app header
  - proposed card display
  - missing-field display
  - saved file path display
  - friendly error output
- [ ] Add timestamp helper using ISO 8601 UTC strings.

## Phase 4: Local JSON Storage

- [ ] Create `sr_chat_poc/storage/file_store.py`.
- [ ] Use JSON files only for local POC state/data; keep business logic in Python modules.
- [ ] On startup, automatically create required folders:
  - `data/chat-sessions/`
  - `data/proposed-cards/`
  - `data/card-versions/`
  - `data/mock-srs/`
  - `data/ai-raw-responses/`
- [ ] Implement JSON write helpers with pretty formatting.
- [ ] Implement chat session persistence:
  - create session
  - update session
  - append messages
  - persist `difyConversationId`
- [ ] Implement proposed card persistence.
- [ ] Implement proposed card version persistence.
- [ ] Implement raw AI response persistence.
- [ ] Implement mock SR persistence.
- [ ] Return file paths from save methods so the CLI can print them.

## Phase 5: AI Provider Interface

- [ ] Create `sr_chat_poc/ai/ai_provider.py`.
- [ ] Define:
  - `AiInput`
  - `AiResult`
  - `AiProvider` protocol or base class
- [ ] Ensure `AiInput` includes:
  - `message`
  - optional `conversation_id`
- [ ] Ensure `AiResult` includes:
  - `message_type`
  - optional `card_draft`
  - `missing_fields`
  - `assistant_message`
  - optional `conversation_id`
  - optional `dify_message_id`
  - optional `raw_response`
  - optional `parse_error`
- [ ] Add provider selection based on `AI_PROVIDER`, defaulting to `dify`.

## Phase 6: Dify Provider

- [ ] Create `sr_chat_poc/ai/providers/dify_provider.py`.
- [ ] Load Dify configuration from environment using `python-dotenv`:
  - `DIFY_API_BASE_URL`
  - `DIFY_API_KEY`
  - `DIFY_USER_ID`
- [ ] Call `POST {DIFY_API_BASE_URL}/chat-messages` with `requests`.
- [ ] Send request body:
  - `inputs.schemaName = "service_request"`
  - `inputs.requiredFields = ["title", "description", "priority"]`
  - `query = user message`
  - `response_mode = "blocking"`
  - `conversation_id = saved conversation id or empty string`
  - `user = DIFY_USER_ID || "local-pm-user"`
- [ ] Include header:
  - `Authorization: Bearer <DIFY_API_KEY>`
  - `Content-Type: application/json`
- [ ] Return Dify `answer`, `conversation_id`, `message_id`, and raw response for downstream parsing and persistence.
- [ ] Handle HTTP and network errors with useful local error messages.
- [ ] Do not call OpenRouter directly from Python.

## Phase 7: Dify Result Parsing and Validation

- [ ] Create `sr_chat_poc/ai/parse_dify_result.py`.
- [ ] Parse `answer` using Python `json.loads`.
- [ ] If parsing fails:
  - preserve raw response
  - return a validation failure result
  - prevent proposed card creation
- [ ] Validate top-level shape:
  - `messageType`
  - `cardDraft`
  - `missingFields`
  - `assistantMessage`
- [ ] Convert Dify camelCase fields into local snake_case result fields where useful.
- [ ] For `messageType: "unknown"`:
  - allow `cardDraft: null`
  - do not create a proposed card
- [ ] For `messageType: "new_sr"`:
  - validate and normalize `cardDraft`
  - ensure `acceptanceCriteria` is a list
  - ensure `dueDate` is a string or `None`
- [ ] Validate priority:
  - if priority is not `low`, `medium`, `high`, or `urgent`, set it to `None`
  - add `priority` to `missingFields` if absent
- [ ] Ensure missing required fields are reflected in `missingFields`:
  - `title`
  - `description`
  - `priority`
- [ ] Deduplicate `missingFields`.

## Phase 8: Rule-Based Debug Provider

- [ ] Create `sr_chat_poc/ai/providers/rule_based_provider.py`.
- [ ] Implement a minimal local fallback for development only.
- [ ] Support the complete test input:
  - `Create a high priority SR for login failures affecting ACME`
- [ ] Support missing-priority input:
  - `Create an SR for ACME`
- [ ] Return `unknown` for unsupported requests.
- [ ] Keep this provider behind `AI_PROVIDER=rule-based`.

## Phase 9: Proposed Card and Mock SR Logic

- [ ] Create `sr_chat_poc/domain/proposed_card.py`.
- [ ] Treat `ProposedSRCard` as the mock local draft shape, not the real production SR schema.
- [ ] Implement proposed card session creation.
- [ ] Determine status:
  - `needs_info` when required fields are missing
  - `ready_for_review` when required fields are complete
- [ ] Implement status updates:
  - `approved`
  - `published`
- [ ] Create `sr_chat_poc/domain/service_request.py`.
- [ ] Implement mock SR creation from an approved proposed card using a simple local mock schema.
- [ ] Include traceability fields in mock SR:
  - mock SR ID
  - proposed card session ID
  - chat session ID
  - created timestamp

## Phase 10: New SR Flow Orchestration

- [ ] Create `sr_chat_poc/flow/handle_new_sr.py`.
- [ ] Keep New SR business flow here instead of inside the CLI.
- [ ] Implement the per-message flow:
  - save user chat message
  - call selected AI provider
  - save raw AI response
  - save returned Dify conversation ID on the chat session
  - save assistant chat message
  - handle invalid JSON without creating a proposed card
  - handle `unknown` without creating a proposed card
  - create proposed card session for `new_sr`
  - save proposed card version with source `ai`
  - return display-ready result to the CLI
- [ ] Ensure Dify performs reasoning while local Python code performs persistence and publishing.

## Phase 11: Terminal CLI

- [ ] Create `sr_chat_poc/cli.py`.
- [ ] Keep this file focused on terminal input/output and approval prompts.
- [ ] On start, print:
  - `New SR Creation POC`
  - `Using AI provider: dify` or active provider
  - `Type a request, or type "exit" to quit.`
- [ ] Read terminal input in a loop using `input()`.
- [ ] Exit cleanly when user types `exit`.
- [ ] Create or reuse one local chat session per CLI run.
- [ ] For unsupported messages, print Dify's assistant message.
- [ ] For valid proposed cards, print:
  - title
  - description
  - priority
  - customer
  - due date
  - acceptance criteria
  - missing fields
- [ ] If missing fields exist:
  - print Dify's clarification question
  - do not ask for approval
  - do not publish a mock SR
- [ ] If no required fields are missing:
  - ask `Approve and publish this SR? (y/n)`
- [ ] If approved:
  - mark proposed card as `approved`
  - create mock SR JSON
  - mark proposed card as `published`
  - save card version with source `publish`
  - print mock SR ID and file path
- [ ] If rejected:
  - leave proposed card as `ready_for_review`
  - return to chat input.

## Phase 12: Dify App Setup Checklist

- [ ] Create a Dify Chatflow or Advanced Chat app.
- [ ] Configure OpenRouter as the model provider inside Dify.
- [ ] Build Dify flow:
  - Start
  - classify message type
  - if `messageType == new_sr`, extract SR fields
  - validate/normalize output
  - return strict JSON only
- [ ] Configure final answer to match the required JSON shape exactly.
- [ ] Ensure no Markdown or prose appears outside JSON.
- [ ] Test Dify directly with:
  - complete SR request
  - missing-priority SR request
  - unsupported request
- [ ] Copy the Dify app API key into local `.env`.

## Phase 13: Manual Test Matrix

- [ ] Create and activate virtual environment:
  - `python -m venv .venv`
  - `source .venv/bin/activate`
- [ ] Install dependencies:
  - `pip install -r requirements.txt`
- [ ] Start the app:
  - `python -m sr_chat_poc.cli`
- [ ] Complete SR input:
  - `Create a high priority SR for login failures affecting ACME`
- [ ] Verify complete SR behavior:
  - Dify returns `messageType: new_sr`
  - priority is `high`
  - customer is `ACME`
  - missing fields is empty
  - proposed card is printed
  - approval prompt appears
  - typing `y` creates a mock SR JSON file
- [ ] Missing priority input:
  - `Create an SR for ACME`
- [ ] Verify missing priority behavior:
  - missing fields includes `priority`
  - assistant asks for priority
  - approval prompt does not appear
  - no mock SR is created
- [ ] Unsupported input:
  - `What is the weather today?`
- [ ] Verify unsupported behavior:
  - message type is `unknown`
  - assistant message is printed
  - no proposed card is created
- [ ] Invalid Dify JSON test:
  - temporarily force Dify or the debug provider to return invalid JSON
  - verify raw response is saved
  - verify friendly error is printed
  - verify no proposed card is created
- [ ] Invalid priority test:
  - force priority outside the allowed set
  - verify priority is nulled
  - verify `priority` is added to `missingFields`

## Phase 14: Acceptance Criteria Verification

- [ ] `pip install -r requirements.txt` works in a virtual environment.
- [ ] `python -m sr_chat_poc.cli` starts terminal chat.
- [ ] App calls Dify using `.env` configuration.
- [ ] Dify response is parsed as strict JSON.
- [ ] Complete test input creates and saves:
  - chat session JSON
  - raw Dify response JSON
  - proposed card JSON
  - proposed card version JSON
- [ ] App prints the proposed card.
- [ ] App asks for approval when required fields are complete.
- [ ] Typing `y` creates a mock SR JSON file.
- [ ] App exits cleanly when user types `exit`.

## Suggested Implementation Order

1. Scaffold Python project and environment files.
2. Add domain types and utility helpers.
3. Build JSON storage layer and folder initialization.
4. Add AI provider interface.
5. Implement rule-based provider for fast local testing.
6. Implement Dify provider.
7. Implement Dify parsing and validation.
8. Implement proposed card and mock SR domain logic.
9. Wire the New SR flow orchestration.
10. Build the terminal CLI.
11. Run local tests with `AI_PROVIDER=rule-based`.
12. Configure Dify/OpenRouter and run end-to-end tests with `AI_PROVIDER=dify`.

## Risks and Mitigations

- [ ] Dify returns prose or Markdown instead of strict JSON.
  - Mitigation: validate JSON locally, save raw response, print a friendly error, and refine the Dify final prompt.
- [ ] Dify returns invalid or unexpected field values.
  - Mitigation: normalize locally and treat invalid required values as missing fields.
- [ ] Conversation context is lost between follow-up messages.
  - Mitigation: persist and reuse `conversation_id` on the chat session.
- [ ] The Dify API key leaks into source control.
  - Mitigation: keep real credentials only in `.env` and commit only `.env.example`.
