"""Loaders for EPD corpus and NABERS national factors."""

from __future__ import annotations

import json
from pathlib import Path

from carbonmatch.config import cfg
from .schema import EPDRecord, NABERSFactor


def load_epd_corpus(path: Path | None = None) -> list[EPDRecord]:
    target = path or (cfg.fixtures_dir / "epd_corpus.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return [EPDRecord.model_validate(item) for item in raw]


def load_nabers_factors(path: Path | None = None) -> dict[str, NABERSFactor]:
    target = path or (cfg.fixtures_dir / "nabers_factors.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return {
        k: NABERSFactor(material_class=k, **v) for k, v in raw.items()
    }
