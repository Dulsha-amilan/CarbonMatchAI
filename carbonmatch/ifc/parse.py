"""Lightweight ISO-10303-21 STEP parser with optional IfcOpenShell delegation (Section 6.2-6.3)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Concrete element classes per Section 6.2 & Table 18
ELEMENT_CLASSES = [
    "IfcWall",
    "IfcWallStandardCase",
    "IfcSlab",
    "IfcColumn",
    "IfcBeam",
    "IfcRoof",
    "IfcCovering",
    "IfcPlate",
    "IfcMember",
    "IfcFooting",
    "IfcPile",
    "IfcCurtainWall",
    "IfcWindow",
    "IfcDoor",
    "IfcStair",
    "IfcRailing",
    "IfcBuildingElementProxy",
]

EXCLUDED_CLASSES = {
    "IFCSPACE",
    "IFCZONE",
    "IFCGRID",
    "IFCANNOTATION",
    "IFCVIRTUALELEMENT",
    "IFCOPENINGELEMENT",
}

CANONICAL_CLASS_NAMES = {cls.upper(): cls for cls in ELEMENT_CLASSES}


@dataclass
class StepEntity:
    eid: int
    ifc_type: str  # uppercase
    args: list[Any]


def _split_top_level(s: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    in_str = False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "'":
            in_str = not in_str
            cur.append(ch)
        elif not in_str:
            if ch == "(":
                depth += 1
                cur.append(ch)
            elif ch == ")":
                depth -= 1
                cur.append(ch)
            elif ch == "," and depth == 0:
                parts.append("".join(cur).strip())
                cur = []
                i += 1
                continue
            else:
                cur.append(ch)
        else:
            cur.append(ch)
        i += 1
    if cur or parts:
        parts.append("".join(cur).strip())
    return parts


def _parse_value(tok: str) -> Any:
    tok = tok.strip()
    if tok == "$" or tok == "*":
        return None
    if tok.startswith("'") and tok.endswith("'"):
        return tok[1:-1]
    if tok.startswith("#"):
        return tok  # reference string like '#15'
    if tok.startswith("(") and tok.endswith(")"):
        inner = tok[1:-1].strip()
        if not inner:
            return []
        return [_parse_value(p) for p in _split_top_level(inner)]
    if tok.startswith(".") and tok.endswith("."):
        return tok.strip(".")
    try:
        if "." in tok or "E" in tok.upper():
            return float(tok)
        return int(tok)
    except ValueError:
        return tok


class ParsedModel:
    """In-memory representation of an IFC STEP model."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.entities: dict[int, StepEntity] = {}
        self.by_type_map: dict[str, list[StepEntity]] = {}
        self.schema = "IFC4"
        self._load(path)

    def _load(self, path: Path) -> None:
        text = path.read_text(encoding="utf-8", errors="replace")
        # Strip C-style comments /* ... */
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
        m = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", text, re.IGNORECASE)
        if m:
            self.schema = m.group(1).upper()

        data_match = re.search(r"DATA;(.*?)ENDSEC;", text, re.DOTALL | re.IGNORECASE)
        if not data_match:
            return
        data_body = data_match.group(1)

        # Join multi-line statements ending with ';'
        stmts = [s.strip() for s in data_body.split(";") if s.strip()]
        stmt_re = re.compile(r"^#(\d+)\s*=\s*([A-Z0-9_]+)\s*\((.*)\)$", re.DOTALL | re.IGNORECASE)
        for stmt in stmts:
            sm = stmt_re.match(stmt)
            if not sm:
                continue
            eid = int(sm.group(1))
            etype = sm.group(2).upper()
            raw_args = sm.group(3)
            args = [_parse_value(p) for p in _split_top_level(raw_args)] if raw_args.strip() else []
            ent = StepEntity(eid=eid, ifc_type=etype, args=args)
            self.entities[eid] = ent
            self.by_type_map.setdefault(etype, []).append(ent)

    def get(self, ref: Any) -> StepEntity | None:
        if isinstance(ref, str) and ref.startswith("#"):
            return self.entities.get(int(ref[1:]))
        return None

    def by_type(self, ifc_class: str) -> list[StepEntity]:
        return self.by_type_map.get(ifc_class.upper(), [])

    def get_in_scope_elements(self) -> list[StepEntity]:
        result: list[StepEntity] = []
        for cls in ELEMENT_CLASSES:
            result.extend(self.by_type(cls))
        return result

    def get_excluded_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for cls in EXCLUDED_CLASSES:
            n = len(self.by_type(cls))
            if n:
                counts[cls] = n
        return counts
