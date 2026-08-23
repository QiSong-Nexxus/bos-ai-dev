"""Environment-backed configuration for the BuildingOS agent."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal, cast

from dotenv import load_dotenv


ThinkingLevel = Literal["minimal", "low", "medium", "high"]
VALID_THINKING_LEVELS = {"minimal", "low", "medium", "high"}


@dataclass(frozen=True)
class Settings:
    """Runtime settings.

    Gemini 3.6 Flash is a stable function-calling model and is the default for the
    local implementation. Override it with GEMINI_MODEL when needed.
    """

    google_api_key: str
    gemini_model: str = "gemini-3.6-flash"
    gemini_thinking_level: ThinkingLevel = "medium"
    scope_model: str = "gemini-3.5-flash-lite"
    scope_thinking_level: ThinkingLevel = "minimal"
    scope_max_output_tokens: int = 64
    gemini_timeout_seconds: int = 60
    gemini_max_retries: int = 2

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        api_key = (
            os.getenv("GOOGLE_API_KEY", "").strip()
            or os.getenv("GEMINI_API_KEY", "").strip()
        )
        thinking_level = os.getenv("GEMINI_THINKING_LEVEL", "medium").strip().lower()
        if thinking_level not in VALID_THINKING_LEVELS:
            allowed = ", ".join(sorted(VALID_THINKING_LEVELS))
            raise ValueError(f"GEMINI_THINKING_LEVEL must be one of: {allowed}.")
        scope_thinking_level = (
            os.getenv("SCOPE_THINKING_LEVEL", "minimal").strip().lower()
        )
        if scope_thinking_level not in VALID_THINKING_LEVELS:
            allowed = ", ".join(sorted(VALID_THINKING_LEVELS))
            raise ValueError(f"SCOPE_THINKING_LEVEL must be one of: {allowed}.")
        return cls(
            google_api_key=api_key,
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.6-flash").strip(),
            gemini_thinking_level=cast(ThinkingLevel, thinking_level),
            scope_model=os.getenv(
                "SCOPE_MODEL", "gemini-3.5-flash-lite"
            ).strip(),
            scope_thinking_level=cast(ThinkingLevel, scope_thinking_level),
            scope_max_output_tokens=int(
                os.getenv("SCOPE_MAX_OUTPUT_TOKENS", "64")
            ),
            gemini_timeout_seconds=int(os.getenv("GEMINI_TIMEOUT_SECONDS", "60")),
            gemini_max_retries=int(os.getenv("GEMINI_MAX_RETRIES", "2")),
        )

    def require_api_key(self) -> None:
        if not self.google_api_key:
            raise RuntimeError(
                "Set GOOGLE_API_KEY or GEMINI_API_KEY before starting the agent."
            )
