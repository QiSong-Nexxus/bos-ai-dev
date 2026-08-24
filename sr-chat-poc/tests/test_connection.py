"""Live timing diagnostic for the same graph used by ``bos_agent.cli``.

This file intentionally makes paid OpenRouter requests. Run it directly; it is
kept outside the offline unit-test directory so normal test discovery cannot make
network calls accidentally.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from langchain.messages import AIMessage, HumanMessage


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from bos_agent.backend import PlaceholderBackend  # noqa: E402
from bos_agent.graph import build_agent_graph  # noqa: E402
from bos_agent.runtime import create_demo_context  # noqa: E402
from bos_agent.settings import Settings  # noqa: E402


DEFAULT_QUERY = (
    "Create a service request draft for a leaking sink in unit 101 "
    "at Maple Heights."
)


@dataclass(frozen=True)
class StepTiming:
    step: str
    seconds: float
    detail: str = ""


def _message_detail(update: dict[str, Any]) -> str:
    messages = update.get("messages") or []
    if not messages:
        return ""
    message = messages[-1]
    if not isinstance(message, AIMessage):
        return type(message).__name__
    if message.tool_calls:
        names = [str(call.get("name", "unknown")) for call in message.tool_calls]
        return f"tool calls: {', '.join(names)}"
    metadata = message.response_metadata or {}
    model = metadata.get("model_name") or metadata.get("model")
    provider = metadata.get("provider")
    parts = [str(value) for value in (model, provider) if value]
    return " / ".join(parts) or "final AI response"


def _step_detail(node: str, update: dict[str, Any]) -> str:
    if node == "scope_guard":
        return f"decision: {update.get('scope_decision', 'unknown')}"
    if node == "agent":
        return _message_detail(update)
    if node == "tools":
        messages = update.get("messages") or []
        return f"{len(messages)} tool result(s)"
    if node == "out_of_scope":
        return "request rejected before main model"
    return ""


def _print_report(timings: list[StepTiming], total_seconds: float) -> None:
    width = max(len(item.step) for item in timings + [StepTiming("TOTAL", 0)])
    print("\nTiming report")
    print(f"{'Step':<{width}}  {'Seconds':>9}  Detail")
    print(f"{'-' * width}  {'-' * 9}  {'-' * 40}")
    for item in timings:
        print(f"{item.step:<{width}}  {item.seconds:>9.3f}  {item.detail}")
    print(f"{'TOTAL':<{width}}  {total_seconds:>9.3f}")


def run_connection_test(query: str, *, json_output: bool = False) -> int:
    timings: list[StepTiming] = []
    total_started = time.perf_counter()

    started = time.perf_counter()
    settings = Settings.from_env()
    settings.require_api_key()
    timings.append(
        StepTiming("load_settings", time.perf_counter() - started, settings.main_model)
    )

    started = time.perf_counter()
    backend = PlaceholderBackend()
    conversation_id = f"connection_test_{uuid.uuid4().hex[:12]}"
    context = create_demo_context(backend, conversation_id=conversation_id)
    graph = build_agent_graph(settings)
    timings.append(StepTiming("build_graph", time.perf_counter() - started))

    config = {
        "configurable": {"thread_id": conversation_id},
        "recursion_limit": 30,
    }
    node_counts: Counter[str] = Counter()
    progress_stream = sys.stderr if json_output else sys.stdout

    print(f"Main model:  {settings.main_model}", file=progress_stream)
    print(f"Scope model: {settings.scope_model}", file=progress_stream)
    if settings.scope_fallback_models:
        print(
            f"Scope fallback: {', '.join(settings.scope_fallback_models)}",
            file=progress_stream,
        )
    print(f"Query:       {query}", file=progress_stream)
    print(
        "Running live OpenRouter timing test…",
        file=progress_stream,
        flush=True,
    )
    previous = time.perf_counter()

    try:
        for chunk in graph.stream(
            {"messages": [HumanMessage(content=query)]},
            config=config,
            context=context,
            stream_mode="updates",
        ):
            completed = time.perf_counter()
            if not isinstance(chunk, dict):
                continue
            for node, update in chunk.items():
                node_counts[node] += 1
                suffix = f" #{node_counts[node]}" if node_counts[node] > 1 else ""
                detail = _step_detail(node, update if isinstance(update, dict) else {})
                timing = StepTiming(node + suffix, completed - previous, detail)
                timings.append(timing)
                print(
                    f"  {timing.step:<18} {timing.seconds:>8.3f}s  {timing.detail}",
                    file=progress_stream,
                )
                previous = completed
    except Exception as error:
        total_seconds = time.perf_counter() - total_started
        timings.append(
            StepTiming("FAILED", time.perf_counter() - previous, type(error).__name__)
        )
        if json_output:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": f"{type(error).__name__}: {error}",
                        "total_seconds": total_seconds,
                        "steps": [asdict(item) for item in timings],
                    },
                    indent=2,
                )
            )
        else:
            _print_report(timings, total_seconds)
            print(f"\nConnection test failed: {type(error).__name__}: {error}")
        return 1

    total_seconds = time.perf_counter() - total_started
    if json_output:
        print(
            json.dumps(
                {
                    "ok": True,
                    "total_seconds": total_seconds,
                    "steps": [asdict(item) for item in timings],
                },
                indent=2,
            )
        )
    else:
        _print_report(timings, total_seconds)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Time each live model/tool step used by the BuildingOS CLI."
    )
    parser.add_argument("--query", default=DEFAULT_QUERY, help="Prompt to benchmark.")
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print a machine-readable final report.",
    )
    args = parser.parse_args()
    return run_connection_test(args.query, json_output=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
