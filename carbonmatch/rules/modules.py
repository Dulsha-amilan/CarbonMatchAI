"""Life cycle module coverage rules (TC06)."""

from __future__ import annotations


def check_modules(
    declared_modules: list[str], required_modules: list[str] | tuple[str, ...]
) -> tuple[bool, str]:
    declared_set = {m.upper() for m in declared_modules}
    req_set = {m.upper() for m in required_modules}
    missing = sorted(req_set - declared_set)
    if missing:
        return False, f"Module coverage shortfall: missing {missing} (declared: {sorted(declared_set)})"
    return True, f"Covers required modules {sorted(req_set)}"
