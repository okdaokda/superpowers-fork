"""Test-runner adapters. A runner is added by writing one module with a class
implementing adapters.base.Adapter and registering it in ADAPTERS."""

from __future__ import annotations

from .base import Adapter, Case, Report
from .pytest import PytestAdapter

ADAPTERS: dict[str, type[Adapter]] = {"pytest": PytestAdapter}


def get(name: str) -> Adapter:
    return ADAPTERS[name]()


__all__ = ["ADAPTERS", "Adapter", "Case", "Report", "get"]
