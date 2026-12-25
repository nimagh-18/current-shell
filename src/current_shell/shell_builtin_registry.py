from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from current_shell.shell_state import ShellState


class BuiltinFunc(Protocol):
    def __call__(self, state: ShellState, args: list[str]) -> int: ...


@dataclass(frozen=True)
class BuiltinSpec:
    name: str
    func: BuiltinFunc
    summary: str
    usage: str | None = None


type BuiltinMap = dict[str, BuiltinSpec]


class BuiltinRegistry:
    """Registry for built-in commands."""

    def __init__(self):
        self._builtins: BuiltinMap = {}

    def register(self, name: str, func: BuiltinFunc):
        if name in self._builtins:
            raise ValueError(f"builtin '{name}' is already registered")

        summary, usage = _extract_summary_and_usage(func)
        self._builtins[name] = BuiltinSpec(
            name=name,
            func=func,
            summary=summary,
            usage=usage,
        )

    def all_builtins(self) -> list[tuple[str, BuiltinSpec]]:
        return list(self._builtins.items())

    def names(self) -> list[str]:
        return list(self._builtins.keys())

    def __getitem__(self, key: str) -> BuiltinSpec:
        return self._builtins[key]

    def __contains__(self, key: str) -> bool:
        return key in self._builtins


def _extract_summary_and_usage(func: BuiltinFunc) -> tuple[str, str | None]:
    doc = (func.__doc__ or "").strip()
    if not doc:
        return "", None

    lines = [line.strip() for line in doc.splitlines() if line.strip()]
    summary = lines[0]

    usage = None
    for i, line in enumerate(lines):
        if line.lower().startswith("usage"):
            if i + 1 < len(lines):
                usage = lines[i + 1]
            break

    return summary, usage
