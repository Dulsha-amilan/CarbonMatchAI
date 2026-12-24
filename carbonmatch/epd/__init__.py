"""EPD data models, corpus loader, and retrieval index (Section 8.4, 9.1)."""

from .index import EPDIndex
from .loader import (
    LiveEPDFetchError,
    fetch_live_epd_corpus,
    load_epd_corpus,
    load_nabers_factors,
    resolve_epd_corpus_path,
)
from .schema import EPDRecord, NABERSFactor
from .sources import EPD_SOURCES, EPDSource, get_enabled_sources

__all__ = [
    "EPD_SOURCES",
    "EPDIndex",
    "EPDRecord",
    "EPDSource",
    "LiveEPDFetchError",
    "NABERSFactor",
    "fetch_live_epd_corpus",
    "get_enabled_sources",
    "load_epd_corpus",
    "load_nabers_factors",
    "resolve_epd_corpus_path",
]
