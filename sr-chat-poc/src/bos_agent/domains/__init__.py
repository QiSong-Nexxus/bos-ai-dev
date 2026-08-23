"""Draft-domain modules registered with the BuildingOS agent."""

from bos_agent.domains.base import DomainModule, DomainRegistry
from bos_agent.domains.registry import DEFAULT_DOMAIN_REGISTRY

__all__ = ["DEFAULT_DOMAIN_REGISTRY", "DomainModule", "DomainRegistry"]
