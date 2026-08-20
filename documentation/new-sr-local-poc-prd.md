# PRD: Local Terminal POC for New SR Creation Flow With Dify + OpenRouter

## Goal

Build a simple local terminal-only POC for the New SR creation flow.

The POC should let a user type a chat message in the terminal, send the message to a Dify Chatflow or Workflow app, receive structured JSON from Dify, create a proposed SR card locally, save everything to JSON files, show the proposed card in the terminal, and optionally approve/publish it into a mock SR JSON file.

No database. No UI. No real GraphQL. No real authentication. No deployment.

## AI Direction

Use Dify from Day 1.

Use OpenRouter as the model provider inside Dify.

The local app should not call OpenRouter directly. The local app should only call Dify.

```txt
Terminal app
-> local AI provider adapter
-> Dify API
-> Dify workflow/chatflow
-> OpenRouter model
```

Dify owns:

- message classification
- New SR field extraction
- missing-field detection
- assistant message generation

Local app owns:

- terminal input/output
- business flow logic in Python modules
- local JSON persistence
- proposed card session lifecycle
- validation of Dify output
- approval/publish flow
- mock SR creation

## Dify Best-Practice Notes

Use Dify's Service API from backend/local Python code only.

Do not expose the Dify API key in frontend/client code. Store it in `.env`.

Use:

```txt
Authorization: Bearer <DIFY_API_KEY>
```

For this terminal POC, use:

```json
"response_mode": "blocking"
```

Streaming can be added later after the basic E2E flow works.

Use Dify `conversation_id` if follow-up messages need prior context. Save the returned `conversation_id` in the local chat session JSON file.

Use a stable `user` value, such as:

```txt
local-pm-user
```

## Dify App Type

Create a Dify Chatflow or Advanced Chat app for this POC.

Recommended Dify workflow:

```txt
Start
-> LLM classify message type
-> IF messageType == new_sr
-> LLM extract SR fields as JSON
-> validate/normalize output
-> return strict JSON
```

The Dify final answer must be strict JSON only. No Markdown. No prose outside JSON.

## Dify API Configuration

Add `.env`:

```env
DIFY_API_BASE_URL=https://api.dify.ai/v1
DIFY_API_KEY=your_dify_app_api_key
DIFY_USER_ID=local-pm-user
AI_PROVIDER=dify
```

If using self-hosted Dify:

```env
DIFY_API_BASE_URL=http://localhost:5001/v1
```

## Dify API Call

Implement in:

```txt
sr_chat_poc/ai/providers/dify_provider.py
```

Call:

```txt
POST {DIFY_API_BASE_URL}/chat-messages
```

Request body:

```json
{
  "inputs": {
    "schemaName": "service_request",
    "requiredFields": ["title", "description", "priority"]
  },
  "query": "Create a high priority SR for login failures affecting ACME",
  "response_mode": "blocking",
  "conversation_id": "",
  "user": "local-pm-user"
}
```

Expected Dify response includes:

- `answer`
- `conversation_id`
- `message_id`

Parse `answer` as JSON.

## Required Dify JSON Output

Dify must return this exact shape:

```json
{
  "messageType": "new_sr",
  "cardDraft": {
    "title": "Login failures affecting ACME",
    "description": "Create a high priority SR for login failures affecting ACME",
    "priority": "high",
    "customer": "ACME",
    "dueDate": null,
    "acceptanceCriteria": []
  },
  "missingFields": [],
  "assistantMessage": "I drafted a new SR for login failures affecting ACME."
}
```

If required fields are missing:

```json
{
  "messageType": "new_sr",
  "cardDraft": {
    "title": "SR for ACME",
    "description": "Create an SR for ACME",
    "priority": null,
    "customer": "ACME",
    "dueDate": null,
    "acceptanceCriteria": []
  },
  "missingFields": ["priority"],
  "assistantMessage": "What priority should this SR have?"
}
```

If unsupported:

```json
{
  "messageType": "unknown",
  "cardDraft": null,
  "missingFields": [],
  "assistantMessage": "This local POC only supports New SR creation."
}
```

## Local Validation

The local app must validate Dify output before saving.

If Dify returns invalid JSON:

- save the raw AI response to chat history
- print a friendly error
- do not create a proposed card

If Dify returns an invalid priority:

- set priority to `None`
- add `priority` to `missingFields`

Valid priorities:

```python
"low" | "medium" | "high" | "urgent"
```

## Scope

Build only the New SR creation flow.

Do not build:

- Edit current card flow
- Update existing SR flow
- Browser UI
- Database integration
- Real Product DB integration
- Real GraphQL calls
- Streaming chat
- Multi-user support

## Tech Requirements

Use:

- Python 3.11+
- Local JSON files for persistence
- Terminal input/output
- Dify Service API
- OpenRouter configured inside Dify

Run locally with:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m sr_chat_poc.cli
```

Optional convenience command:

```bash
python main.py
```

## Suggested File Structure

```txt
sr-chat-poc/
  README.md
  requirements.txt
  .env.example
  main.py
  sr_chat_poc/
    __init__.py
    cli.py
    flow/
      __init__.py
      handle_new_sr.py
    ai/
      __init__.py
      ai_provider.py
      parse_dify_result.py
      providers/
        __init__.py
        dify_provider.py
        rule_based_provider.py
    storage/
      __init__.py
      file_store.py
    domain/
      __init__.py
      types.py
      proposed_card.py
      service_request.py
    utils/
      __init__.py
      ids.py
      format.py
  data/
    chat-sessions/
    proposed-cards/
    card-versions/
    mock-srs/
    ai-raw-responses/
```

## AI Provider Interface

Create:

```txt
sr_chat_poc/ai/ai_provider.py
```

Recommended shape:

```python
from dataclasses import dataclass
from typing import Any, Literal, Protocol

MessageType = Literal["new_sr", "edit_current_card", "update_existing_sr", "unknown"]

@dataclass
class AiInput:
    message: str
    conversation_id: str | None = None

@dataclass
class AiResult:
    message_type: MessageType
    card_draft: dict[str, Any] | None
    missing_fields: list[str]
    assistant_message: str
    conversation_id: str | None = None
    dify_message_id: str | None = None
    raw_response: Any | None = None
    parse_error: str | None = None

class AiProvider(Protocol):
    def process_message(self, input: AiInput) -> AiResult:
        ...
```

Use `AI_PROVIDER=dify` by default.

Keep `rule_based_provider.py` only as a fallback for local debugging.

## Data Storage

Store local JSON files under `data/`.

JSON files are only for local POC state and data. Business logic should remain in Python modules, not encoded into JSON files.

Required folders:

```txt
data/chat-sessions/
data/proposed-cards/
data/card-versions/
data/mock-srs/
data/ai-raw-responses/
```

The app should create these folders automatically.

## Chat Session Shape

```python
ChatSession = {
    "id": str,
    "difyConversationId": str | None,
    "createdAt": str,
    "updatedAt": str,
    "messages": list[ChatMessage],
}
```

```python
ChatMessage = {
    "id": str,
    "role": "user" | "assistant" | "system",
    "content": str,
    "messageType": MessageType | None,
    "difyMessageId": str | None,
    "createdAt": str,
}
```

## Proposed Card Shape

This is a simplified mock SR draft schema for the local POC. Do not import or depend on the full real product SR schema in the first phase. A later phase can add a mapping layer from this mock draft shape to the real product SR schema.

```python
ProposedSRCard = {
    "title": str | None,
    "description": str | None,
    "priority": "low" | "medium" | "high" | "urgent" | None,
    "customer": str | None,
    "dueDate": str | None,
    "acceptanceCriteria": list[str],
    "sourceMessage": str,
}
```

```python
ProposedCardSession = {
    "id": str,
    "chatSessionId": str,
    "messageType": "new_sr",
    "status": "draft" | "needs_info" | "ready_for_review" | "approved" | "published",
    "cardDraft": ProposedSRCard,
    "missingFields": list[str],
    "createdAt": str,
    "updatedAt": str,
}
```

## Terminal Flow

Keep the CLI thin. It should handle terminal input/output and delegate New SR behavior to reusable Python flow/domain modules.

When the user runs:

```bash
python -m sr_chat_poc.cli
```

Show:

```txt
New SR Creation POC
Using AI provider: dify
Type a request, or type "exit" to quit.

You:
```

When the user enters a message:

1. Create or reuse local chat session.
2. Save user message.
3. Send message to Dify.
4. Save raw Dify response.
5. Parse and validate Dify JSON answer.
6. If unsupported, print assistant message.
7. If `new_sr`, create proposed card session.
8. Save proposed card version with source `ai`.
9. Save assistant message.
10. Print proposed card.
11. If fields are missing, print Dify's clarification question.
12. If fields are complete, ask whether to approve and publish.
13. If approved, create mock SR JSON.
14. Print mock SR ID and file path.

## Approval Flow

The published SR JSON is also a mock local schema for the POC. It should capture enough data to prove the approval/publish flow, plus traceability back to the proposed card and chat session. It is not the real production SR schema.

If no required fields are missing, ask:

```txt
Approve and publish this SR? (y/n)
```

If user types `y` or `yes`:

1. Mark proposed card session as `approved`.
2. Create mock SR.
3. Mark proposed card session as `published`.
4. Save proposed card version with source `publish`.
5. Print saved file path.

## Acceptance Criteria

The POC is done when:

1. `pip install -r requirements.txt` works in a virtual environment.
2. `python -m sr_chat_poc.cli` starts terminal chat.
3. App calls Dify using `.env` configuration.
4. Dify response is parsed as strict JSON.
5. User can enter:
   ```txt
   Create a high priority SR for login failures affecting ACME
   ```
6. App creates and saves:
   - chat session JSON
   - raw Dify response JSON
   - proposed card JSON
   - proposed card version JSON
7. App prints the proposed card.
8. App asks for approval.
9. Typing `y` creates a mock SR JSON file.
10. App exits cleanly when user types `exit`.

## Testing Instructions

Test complete input:

```txt
Create a high priority SR for login failures affecting ACME
```

Expected:

- Dify returns `messageType: new_sr`
- priority is `high`
- customer is `ACME`
- no missing required fields
- approval prompt appears
- typing `y` creates a mock SR file

Test missing priority:

```txt
Create an SR for ACME
```

Expected:

- missing fields includes `priority`
- assistant asks for priority
- no mock SR is published yet

## Implementation Notes

Keep the code simple.

Do not let Dify write files or perform publish actions.

Dify reasons. The local app executes.

This separation is important because later the same local app can support:

- Dify
- LangGraph
- direct OpenAI/OpenRouter
- internal AI gateway

without rewriting the proposed-card and publish flow.
