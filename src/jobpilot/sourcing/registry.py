"""Source name to source instance."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import httpx

from jobpilot.sourcing.ashby import AshbySource
from jobpilot.sourcing.greenhouse import GreenhouseSource
from jobpilot.sourcing.lever import LeverSource
from jobpilot.sourcing.ports import SourcePort
from jobpilot.sourcing.smartrecruiters import SmartRecruitersSource

_FACTORIES: dict[str, Callable[[httpx.AsyncClient | None], SourcePort]] = {
    "greenhouse": lambda client: GreenhouseSource(client=client),
    "lever": lambda client: LeverSource(client=client),
    "ashby": lambda client: AshbySource(client=client),
    "smartrecruiters": lambda client: SmartRecruitersSource(client=client),
}

SOURCE_NAMES: tuple[str, ...] = tuple(_FACTORIES)


def build_sources(
    names: Sequence[str],
    client: httpx.AsyncClient | None = None,
) -> list[SourcePort]:
    """Instantiate the named sources, or say which names were valid."""
    unknown = [name for name in names if name not in _FACTORIES]
    if unknown:
        raise ValueError(
            f"unknown source(s): {', '.join(unknown)}; valid: {', '.join(SOURCE_NAMES)}"
        )
    return [_FACTORIES[name](client) for name in names]
