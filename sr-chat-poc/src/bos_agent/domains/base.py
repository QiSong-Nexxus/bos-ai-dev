"""Registration primitives for independently deployable draft domains."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from langchain_core.tools import BaseTool


@dataclass(frozen=True)
class DomainModule:
    """Prompt instructions and bounded tools contributed by one draft domain."""

    key: str
    display_name: str
    instructions: str
    tools: tuple[BaseTool, ...]


class DomainRegistry:
    """Validated collection consumed by the shared graph and prompt builder."""

    def __init__(self, modules: Iterable[DomainModule]) -> None:
        indexed: dict[str, DomainModule] = {}
        tool_names: set[str] = set()
        for module in modules:
            if module.key in indexed:
                raise ValueError(f"Duplicate domain key: {module.key}.")
            duplicates = tool_names.intersection(tool.name for tool in module.tools)
            if duplicates:
                raise ValueError(
                    f"Duplicate tool names in domain '{module.key}': {sorted(duplicates)}."
                )
            indexed[module.key] = module
            tool_names.update(tool.name for tool in module.tools)
        self._modules = indexed

    @property
    def modules(self) -> tuple[DomainModule, ...]:
        return tuple(self._modules.values())

    @property
    def tools(self) -> tuple[BaseTool, ...]:
        return tuple(tool for module in self.modules for tool in module.tools)

    @property
    def instructions(self) -> str:
        return "\n\n".join(module.instructions.strip() for module in self.modules)

    @property
    def catalog(self) -> list[dict[str, str]]:
        return [
            {"key": module.key, "display_name": module.display_name}
            for module in self.modules
        ]
