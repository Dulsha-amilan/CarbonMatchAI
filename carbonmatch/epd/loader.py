"""Loaders for EPD corpus and NABERS national factors."""

from __future__ import annotations

import json
from pathlib import Path

from carbonmatch.config import cfg

from .schema import EPDRecord, NABERSFactor


def resolve_epd_corpus_path(path: Path | None = None) -> Path:
    """Prefer a refreshed local corpus, falling back to bundled demo data."""
    if path is not None:
        return path
    if cfg.epd_index_path.is_file():
        return cfg.epd_index_path
    return cfg.fixtures_dir / "epd_corpus.json"


def load_epd_corpus(path: Path | None = None) -> list[EPDRecord]:
    target = resolve_epd_corpus_path(path)
    raw = json.loads(target.read_text(encoding="utf-8"))
    return [EPDRecord.model_validate(item) for item in raw]


def load_nabers_factors(path: Path | None = None) -> dict[str, NABERSFactor]:
    target = path or (cfg.fixtures_dir / "nabers_factors.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return {
        k: NABERSFactor(material_class=k, **v) for k, v in raw.items()
    }
