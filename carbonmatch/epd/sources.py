"""EPD source metadata and registry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class EPDSource:
    name: str
    base_url: str
    jurisdiction: str
    enabled: bool = True


EPD_SOURCES: tuple[EPDSource, ...] = (
    EPDSource(
        name="epd-australasia",
        base_url="https://epd-australasia.com/",
        jurisdiction="AU/NZ",
    ),
    EPDSource(
        name="ec3",
        base_url="https://buildingtransparency.org/ec3/",
        jurisdiction="Global",
    ),
)


def get_enabled_sources(sources: Iterable[EPDSource] = EPD_SOURCES) -> tuple[EPDSource, ...]:
    return tuple(source for source in sources if source.enabled)
