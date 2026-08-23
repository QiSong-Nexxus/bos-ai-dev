"""Default draft-domain registry used by the application."""

from bos_agent.domains.base import DomainModule, DomainRegistry
from bos_agent.domains.service_request import SERVICE_REQUEST_DOMAIN


DEFAULT_DOMAIN_REGISTRY = DomainRegistry([SERVICE_REQUEST_DOMAIN])
