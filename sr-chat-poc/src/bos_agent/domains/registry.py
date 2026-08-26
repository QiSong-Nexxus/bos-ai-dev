"""Default draft-domain registry used by the application."""

from bos_agent.backend import Backend
from bos_agent.attachments import AttachmentStore
from bos_agent.domains.base import DomainModule, DomainRegistry
from bos_agent.domains.invoice import (
    INVOICE_DOMAIN,
    OpenRouterQwenInvoiceExtractionService,
    PlaceholderInvoiceService,
)
from bos_agent.domains.service_request import (
    PlaceholderServiceRequestService,
    SERVICE_REQUEST_DOMAIN,
)
from bos_agent.ui_draft_api import PlaceholderUIDraftAPI


DEFAULT_DOMAIN_REGISTRY = DomainRegistry([SERVICE_REQUEST_DOMAIN, INVOICE_DOMAIN])


def create_placeholder_backend(settings=None, *, invoice_extractor=None) -> Backend:
    """Compose placeholder adapters for the currently registered domains."""

    ui_drafts = PlaceholderUIDraftAPI()
    attachments = AttachmentStore()
    extractor = invoice_extractor
    if extractor is None and settings is not None:
        extractor = OpenRouterQwenInvoiceExtractionService(settings)
    services = {
        SERVICE_REQUEST_DOMAIN.key: PlaceholderServiceRequestService(ui_drafts),
        INVOICE_DOMAIN.key: PlaceholderInvoiceService(
            ui_drafts=ui_drafts,
            attachments=attachments,
            extractor=extractor,
        ),
    }
    return Backend(services, ui_drafts=ui_drafts)
