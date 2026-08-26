"""Environment-backed OpenRouter configuration for the BuildingOS agent."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal, cast

from dotenv import load_dotenv


ReasoningEffort = Literal[
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
]
PdfEngine = Literal["cloudflare-ai", "mistral-ocr", "native"]

VALID_REASONING_EFFORTS = {
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
}
VALID_PDF_ENGINES = {"cloudflare-ai", "mistral-ocr", "native"}


def _csv_env(name: str, default: str) -> tuple[str, ...]:
    return tuple(
        value.strip()
        for value in os.getenv(name, default).split(",")
        if value.strip()
    )


def _reasoning_effort(name: str, default: str) -> ReasoningEffort:
    value = os.getenv(name, default).strip().lower()
    if value not in VALID_REASONING_EFFORTS:
        allowed = ", ".join(sorted(VALID_REASONING_EFFORTS))
        raise ValueError(f"{name} must be one of: {allowed}.")
    return cast(ReasoningEffort, value)


@dataclass(frozen=True)
class Settings:
    """OpenRouter models, privacy controls, and request limits."""

    openrouter_api_key: str
    main_model: str = "qwen/qwen3.8-27b"
    main_fallback_models: tuple[str, ...] = ("qwen/qwen3.6-35b-a3b",)
    main_temperature: float = 0.0
    main_reasoning_effort: ReasoningEffort = "low"
    main_max_output_tokens: int = 4096
    main_provider_only: tuple[str, ...] = (
        "parasail",
        "venice",
        "coreweave",
    )
    pdf_engine: PdfEngine = "mistral-ocr"
    timeout_seconds: int = 60
    max_retries: int = 2
    invoice_model: str | None = None
    invoice_fallback_models: tuple[str, ...] | None = None
    invoice_timeout_seconds: int = 180
    invoice_max_retries: int = 2

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        pdf_engine = os.getenv("OPENROUTER_PDF_ENGINE", "mistral-ocr").strip()
        if pdf_engine not in VALID_PDF_ENGINES:
            allowed = ", ".join(sorted(VALID_PDF_ENGINES))
            raise ValueError(f"OPENROUTER_PDF_ENGINE must be one of: {allowed}.")

        main_model = os.getenv(
            "OPENROUTER_MAIN_MODEL", "qwen/qwen3.8-27b"
        ).strip()
        main_fallback_models = _csv_env(
            "OPENROUTER_MAIN_FALLBACK_MODELS", "qwen/qwen3.6-35b-a3b"
        )
        configured_invoice_model = os.getenv("OPENROUTER_INVOICE_MODEL", "").strip()
        configured_invoice_fallbacks = os.getenv(
            "OPENROUTER_INVOICE_FALLBACK_MODELS"
        )
        return cls(
            openrouter_api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
            main_model=main_model,
            main_fallback_models=main_fallback_models,
            main_temperature=float(
                os.getenv("OPENROUTER_MAIN_TEMPERATURE", "0")
            ),
            main_reasoning_effort=_reasoning_effort(
                "OPENROUTER_MAIN_REASONING_EFFORT", "low"
            ),
            main_max_output_tokens=int(
                os.getenv("OPENROUTER_MAIN_MAX_OUTPUT_TOKENS", "4096")
            ),
            main_provider_only=_csv_env(
                "OPENROUTER_MAIN_PROVIDERS", "parasail,venice,coreweave"
            ),
            pdf_engine=cast(PdfEngine, pdf_engine),
            timeout_seconds=int(os.getenv("OPENROUTER_TIMEOUT_SECONDS", "60")),
            max_retries=int(os.getenv("OPENROUTER_MAX_RETRIES", "2")),
            invoice_model=configured_invoice_model or main_model,
            invoice_fallback_models=(
                tuple(
                    value.strip()
                    for value in configured_invoice_fallbacks.split(",")
                    if value.strip()
                )
                if configured_invoice_fallbacks is not None
                else main_fallback_models
            ),
            invoice_timeout_seconds=int(
                os.getenv("OPENROUTER_INVOICE_TIMEOUT_SECONDS", "180")
            ),
            invoice_max_retries=int(
                os.getenv("OPENROUTER_INVOICE_MAX_RETRIES", "2")
            ),
        )

    def require_api_key(self) -> None:
        if not self.openrouter_api_key:
            raise RuntimeError("Set OPENROUTER_API_KEY before starting the agent.")

    @property
    def resolved_invoice_model(self) -> str:
        return self.invoice_model or self.main_model

    @property
    def resolved_invoice_fallback_models(self) -> tuple[str, ...]:
        if self.invoice_fallback_models is None:
            return self.main_fallback_models
        return self.invoice_fallback_models

    def provider_routing(self) -> dict[str, object]:
        """Return the main model's provider and privacy policy."""

        providers = self.main_provider_only
        return {
            "only": list(providers),
            "order": list(providers),
            "allow_fallbacks": True,
            "require_parameters": True,
            "data_collection": "deny",
            "zdr": True,
        }
