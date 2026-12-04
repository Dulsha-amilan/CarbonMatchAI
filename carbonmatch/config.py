"""Central configuration for CarbonMatchAI (Section 9.10).

All thresholds, model choices, generic material names, and source endpoints
live here and are overridable by environment variables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_float(name: str, default: float) -> float:
    val = os.getenv(name)
    return float(val) if val is not None else default


def _env_int(name: str, default: int) -> int:
    val = os.getenv(name)
    return int(val) if val is not None else default


@dataclass
class Config:
    # Model settings (Section 8.2)
    anthropic_api_key: str | None = field(
        default_factory=lambda: os.getenv("ANTHROPIC_API_KEY")
    )
    use_mock_llm_if_no_key: bool = field(
        default_factory=lambda: os.getenv("CARBONMATCH_USE_MOCK_LLM", "true").lower() == "true"
    )
    model_interpret: str = field(
        default_factory=lambda: os.getenv("CARBONMATCH_MODEL_INTERPRET", "claude-haiku-5-5")
    )
    model_match: str = field(
        default_factory=lambda: os.getenv("CARBONMATCH_MODEL_MATCH", "claude-sonnet-5-5")
    )
    model_infer: str = field(
        default_factory=lambda: os.getenv("CARBONMATCH_MODEL_INFER", "claude-opus-5-5")
    )
    model_verify: str = field(
        default_factory=lambda: os.getenv("CARBONMATCH_MODEL_VERIFY", "claude-haiku-5-5")
    )

    # Budgets & control rules (Section 5.7, Table 15)
    max_turns_per_agent: int = field(
        default_factory=lambda: _env_int("CARBONMATCH_MAX_TURNS", 8)
    )
    max_project_tokens: int = field(
        default_factory=lambda: _env_int("CARBONMATCH_MAX_PROJECT_TOKENS", 500_000)
    )
    max_consecutive_tool_failures: int = field(
        default_factory=lambda: _env_int("CARBONMATCH_MAX_TOOL_FAILURES", 2)
    )
    confidence_threshold: float = field(
        default_factory=lambda: _env_float("CARBONMATCH_CONFIDENCE_THRESHOLD", 0.70)
    )
    interpretation_confidence_threshold: float = field(
        default_factory=lambda: _env_float("CARBONMATCH_INTERPRET_CONFIDENCE", 0.65)
    )

    # Intake limits (Section 6.1)
    max_ifc_size_mb: int = field(
        default_factory=lambda: _env_int("CARBONMATCH_MAX_IFC_MB", 500)
    )

    # Generic material names treated as missing (Section 6.8)
    generic_material_names: tuple[str, ...] = (
        "default",
        "finish",
        "material",
        "generic",
        "none",
        "unknown",
        "tbd",
        "<unnamed>",
    )

    # Required life cycle modules (Section 3.1)
    default_modules_required: tuple[str, ...] = ("A1", "A2", "A3")

    # Paths
    prompts_dir: Path = field(default_factory=lambda: BASE_DIR / "docs" / "prompts")
    fixtures_dir: Path = field(default_factory=lambda: BASE_DIR / "tests" / "fixtures")
    db_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("CARBONMATCH_DB_PATH", str(BASE_DIR / "data" / "carbonmatch.db"))
        )
    )

    def model_for(self, agent_name: str) -> str:
        mapping = {
            "interpret": self.model_interpret,
            "match": self.model_match,
            "infer": self.model_infer,
            "verify": self.model_verify,
        }
        return mapping.get(agent_name, self.model_interpret)


cfg = Config()
