# New SR Local Terminal POC

Local terminal-only Python POC for creating a proposed Service Request through Dify.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Then edit `.env` and set `DIFY_API_KEY`.

## Run

The full chat command will be implemented in a later phase:

```bash
python -m sr_chat_poc.cli
```

Optional convenience entrypoint:

```bash
python main.py
```

## Current Status

Phase 1 scaffold is complete. Flow, storage, AI provider, and CLI behavior are intentionally not implemented yet.
