"""Qwen/OpenRouter Invoice extraction adapter and offline fake."""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass
from typing import Protocol

from langchain.messages import HumanMessage
from langchain_openrouter import ChatOpenRouter

from bos_agent.domains.invoice.invoice_schema import InvoiceExtractionDocument
from bos_agent.settings import Settings


EXTRACTION_PROMPT = """You are an invoice data extractor. Extract fields exactly
as they appear in the supplied invoice and return only the provided structured
schema. Use null when a nullable value cannot be determined. Never invent values.
Dates must use ISO 8601 with timezone Z. Each invoice line item becomes one entry;
price is the unit price. expensePeriod.type is RECURRING only for a recurring
service, otherwise ONE_TIME. Extract the reported HST/GST and grand total into
_validation. Ignore non-billing attachment pages."""


@dataclass(frozen=True)
class InvoiceSource:
    attachment_id: str
    file_name: str
    mime_type: str
    sha256: str
    data: bytes


@dataclass(frozen=True)
class InvoiceExtractionResult:
    document: InvoiceExtractionDocument
    parse_method: str
    runtime_seconds: float


class InvoiceExtractionService(Protocol):
    def extract(self, document: InvoiceSource) -> InvoiceExtractionResult: ...


class InvoiceExtractionUnavailableError(RuntimeError):
    pass


class UnavailableInvoiceExtractionService:
    def extract(self, document: InvoiceSource) -> InvoiceExtractionResult:
        raise InvoiceExtractionUnavailableError(
            "Invoice extraction is not configured for this application instance."
        )


class FakeInvoiceExtractionService:
    """Deterministic adapter used by offline service, graph, and UI tests."""

    def __init__(self, result: InvoiceExtractionDocument) -> None:
        self.result = result
        self.calls: list[InvoiceSource] = []

    def extract(self, document: InvoiceSource) -> InvoiceExtractionResult:
        self.calls.append(document)
        return InvoiceExtractionResult(
            document=self.result.model_copy(deep=True),
            parse_method="fake",
            runtime_seconds=0.0,
        )


class OpenRouterQwenInvoiceExtractionService:
    """Dedicated schema-constrained Qwen client for digital and scanned PDFs."""

    def __init__(self, settings: Settings) -> None:
        model_kwargs: dict[str, object] = {}
        if settings.resolved_invoice_fallback_models:
            model_kwargs["models"] = list(settings.resolved_invoice_fallback_models)
        self._model = ChatOpenRouter(
            model=settings.resolved_invoice_model,
            api_key=settings.openrouter_api_key,
            temperature=0,
            max_tokens=settings.main_max_output_tokens,
            openrouter_provider=settings.provider_routing(),
            model_kwargs=model_kwargs,
            plugins=[
                {"id": "file-parser", "pdf": {"engine": settings.pdf_engine}}
            ],
            timeout=settings.invoice_timeout_seconds * 1000,
            max_retries=settings.invoice_max_retries,
        ).with_structured_output(
            InvoiceExtractionDocument,
            method="function_calling",
            strict=True,
        )

    @staticmethod
    def _digital_text(data: bytes) -> str | None:
        try:
            import pypdf

            reader = pypdf.PdfReader(io.BytesIO(data))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception:
            return None
        normalized = text.strip()
        return normalized if len(normalized) >= 20 else None

    def extract(self, document: InvoiceSource) -> InvoiceExtractionResult:
        started = time.monotonic()
        text = self._digital_text(document.data)
        if text is not None:
            message = HumanMessage(
                content=f"{EXTRACTION_PROMPT}\n\nInvoice text:\n{text}"
            )
            parse_method = "digital"
        else:
            encoded = base64.b64encode(document.data).decode("ascii")
            message = HumanMessage(
                content=[
                    {"type": "text", "text": EXTRACTION_PROMPT},
                    {
                        "type": "file",
                        "file": {
                            "filename": document.file_name,
                            "file_data": f"data:application/pdf;base64,{encoded}",
                        },
                    },
                ]
            )
            parse_method = "mistral_ocr"
        extracted = self._model.invoke([message])
        if not isinstance(extracted, InvoiceExtractionDocument):
            extracted = InvoiceExtractionDocument.model_validate(extracted)
        return InvoiceExtractionResult(
            document=extracted,
            parse_method=parse_method,
            runtime_seconds=round(time.monotonic() - started, 3),
        )
