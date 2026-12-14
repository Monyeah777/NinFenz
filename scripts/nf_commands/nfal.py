"""Dispatch optional command families kept outside the main CLI body."""
from __future__ import annotations

from core import cli_bridge


def run(args, resolve_bridge_paths) -> int:
    """Dispatch optional command families kept outside the main CLI body."""
    resolve_bridge_paths(args)
    return cli_bridge.run(args)
