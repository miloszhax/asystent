"""Wspólne elementy obu silników (bez zależności od konkretnego dostawcy)."""
from __future__ import annotations

from typing import Protocol


class UI(Protocol):
    def log(self, text: str, kind: str = "info") -> None: ...
    def confirm(self, action: str, reason: str) -> bool: ...
    def confirm_actions(self, descriptions: list[str]) -> bool: ...


class StoppedByUser(Exception):
    pass
