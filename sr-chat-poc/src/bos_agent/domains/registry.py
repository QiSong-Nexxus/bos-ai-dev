"""Default draft-domain registry used by the application."""

from bos_agent.backend import Backend
from bos_agent.domains.base import DomainModule, DomainRegistry
from bos_agent.domains.service_request import (
    PlaceholderServiceRequestService,
    SERVICE_REQUEST_DOMAIN,
)


DEFAULT_DOMAIN_REGISTRY = DomainRegistry([SERVICE_REQUEST_DOMAIN])


def create_placeholder_backend() -> Backend:
    """Compose placeholder adapters for the currently registered domains."""

    return Backend(
        {SERVICE_REQUEST_DOMAIN.key: PlaceholderServiceRequestService()}
    )
