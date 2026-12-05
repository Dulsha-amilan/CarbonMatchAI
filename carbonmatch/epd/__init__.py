"""EPD data models, corpus loader, and retrieval index (Section 8.4, 9.1)."""

from .index import EPDIndex
from .loader import load_epd_corpus, load_nabers_factors
from .schema import EPDRecord, NABERSFactor
from .sources import EPDSource, EPD_SOURCES, get_enabled_sources

__all__ = [
    "EPDIndex",
    "EPDRecord",
    "NABERSFactor",
    "load_epd_corpus",
    "load_nabers_factors",
]
