"""Resolution graph domain: judge schema, status precedence, synthesis (N412/N413/N421/N422).

JudgeEdgePayload: typed, validated output from a judge process/LLM.
validate_judge_edge: strict schema enforcer (allowlist + structural, ST311).
STATUS_PRECEDENCE: frozen policy for derived status projection (N413/N4131).
_REL_TO_DERIVED_STATUS: maps edge rel → projected fact status on dst.

Pattern mirrors domain/fact.py (FactExtractionProtocol seam, D29).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

# N412/N4121: allowed rels for judge output; derived_from is internal (N421 synthesis only)
JUDGE_REL_ALLOWLIST: frozenset[str] = frozenset({"supersedes", "corroborates", "contradicts"})

# N413/N4131: precedence order; higher int wins in derived status projection
# superseded > contradicted > corroborated > canonical > raw (synthesized = derived floor)
STATUS_PRECEDENCE: dict[str, int] = {
    "raw": 0,
    "canonical": 1,
    "synthesized": 1,
    "corroborated": 2,
    "contradicted": 3,
    "superseded": 4,
}

# Mapping: edge rel (on dst side) → derived status projected onto dst fact
_REL_TO_DERIVED_STATUS: dict[str, str] = {
    "supersedes": "superseded",
    "contradicts": "contradicted",
    "corroborates": "corroborated",
}


class JudgeEdgeError(ValueError):
    """Raised when judge output fails schema validation (N412/N4121)."""


@dataclass(frozen=True, slots=True)
class JudgeEdgePayload:
    """Validated judge output: typed directed edge between two facts (N412/ST311).

    rel: one of JUDGE_REL_ALLOWLIST (supersedes | corroborates | contradicts).
    reason: dict with required 'why' string + 'signals' list (N4121).
    confidence: judge certainty [0,1].
    """

    src: UUID
    dst: UUID
    rel: str
    confidence: float
    reason: dict[str, Any] = field(default_factory=dict)


def validate_judge_edge(raw: str) -> JudgeEdgePayload:
    """Parse + validate raw judge JSON → JudgeEdgePayload (N412/ST311).

    Rejection rules:
      - Non-JSON        → JudgeEdgeError
      - root not dict   → JudgeEdgeError
      - rel not in JUDGE_REL_ALLOWLIST → JudgeEdgeError
      - missing src/dst/rel/confidence → JudgeEdgeError
      - reason missing 'why' or 'signals' → JudgeEdgeError
    """
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise JudgeEdgeError(f"non-JSON judge output: {exc}") from exc

    if not isinstance(data, dict):
        raise JudgeEdgeError("root must be a JSON object")

    for field_name in ("src", "dst", "rel", "confidence"):
        if field_name not in data:
            raise JudgeEdgeError(f"missing required field: {field_name!r}")

    rel = data["rel"]
    if rel not in JUDGE_REL_ALLOWLIST:
        raise JudgeEdgeError(
            f"rel {rel!r} not in allowlist {sorted(JUDGE_REL_ALLOWLIST)}"
        )

    try:
        src = UUID(str(data["src"]))
        dst = UUID(str(data["dst"]))
    except (ValueError, AttributeError) as exc:
        raise JudgeEdgeError(f"src/dst must be valid UUIDs: {exc}") from exc

    if not isinstance(data["confidence"], (int, float)):
        raise JudgeEdgeError("confidence must be a number")

    reason = data.get("reason", {})
    if not isinstance(reason, dict):
        raise JudgeEdgeError("reason must be an object")
    if "why" not in reason:
        raise JudgeEdgeError("reason.why is required")
    if "signals" not in reason or not isinstance(reason["signals"], list):
        raise JudgeEdgeError("reason.signals must be an array")

    return JudgeEdgePayload(
        src=src,
        dst=dst,
        rel=rel,
        confidence=float(data["confidence"]),
        reason=dict(reason),
    )
