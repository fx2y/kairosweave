"""Fact extraction contract: protocol, payload type, validator, error (N311/D29 pattern).

Mirrors ExtractorProtocol seam (mention.py) for composable LLM adapter wiring.
REQUIRED_KEYS enforced strictly: missing OR extra keys both rejected.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

# N311: exact expected keys in raw LLM output (no more, no less)
REQUIRED_KEYS: frozenset[str] = frozenset(
    {"assertion", "validAt", "invalidAt", "mentions", "confidence", "evidence_spans"}
)


class FactExtractionError(ValueError):
    """Raised when raw LLM output fails validation (N311).

    retryable=True → transient (non-JSON parse); False → structural (wrong schema).
    Used by FactIngestService.emit_failure to classify retry eligibility (N314).
    """

    def __init__(self, detail: str, retryable: bool = False) -> None:
        super().__init__(detail)
        self.detail = detail
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class FactPayload:
    """Validated, typed LLM extraction result (N311).

    valid_at: ISO-8601 lower bound (inclusive).
    invalid_at: ISO-8601 upper bound (exclusive) or None for open range.
    mentions: entity identifiers (UUID strings or labels) from the claim.
    evidence_spans: list of span dicts {start, end, content_id?, text?}.
    """

    assertion: str
    valid_at: str
    invalid_at: str | None
    mentions: list[str]
    confidence: float
    evidence_spans: list[dict[str, Any]] = field(default_factory=list)


@runtime_checkable
class FactExtractionProtocol(Protocol):
    """Composable LLM adapter interface – same seam as ExtractorProtocol (D29/N512)."""

    def extract(self, prompt: str) -> list[FactPayload]:
        """Return validated FactPayload list from prompt. Must be pure + side-effect-free."""
        ...


class NoopFactExtractor:
    """Baseline no-op adapter for local/test runs without LLM (N321/D29 pattern).

    Complies with FactExtractionProtocol; always returns [].
    Replace with real LLM adapter for production extraction.
    """

    def extract(self, prompt: str) -> list[FactPayload]:  # noqa: ARG002
        """Return empty list; complies with FactExtractionProtocol."""
        return []


def validate_raw(raw: str) -> FactPayload:
    """Parse + validate raw LLM JSON output → FactPayload (N311).

    Rejection rules:
      - Non-JSON → FactExtractionError(retryable=True)   (transient)
      - Wrong keys (missing/extra) → retryable=False     (structural)
      - Bad types → retryable=False                      (structural)
    """
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise FactExtractionError(f"non-JSON output: {exc}", retryable=True) from exc

    if not isinstance(data, dict):
        raise FactExtractionError("root must be a JSON object", retryable=False)

    got = frozenset(data.keys())
    missing = REQUIRED_KEYS - got
    extra = got - REQUIRED_KEYS
    if missing or extra:
        raise FactExtractionError(
            f"key mismatch: missing={sorted(missing)}, extra={sorted(extra)}",
            retryable=False,
        )

    if not isinstance(data["assertion"], str) or not data["assertion"].strip():
        raise FactExtractionError("assertion must be a non-empty string", retryable=False)
    if not isinstance(data["validAt"], str):
        raise FactExtractionError("validAt must be a string", retryable=False)
    if data["invalidAt"] is not None and not isinstance(data["invalidAt"], str):
        raise FactExtractionError("invalidAt must be a string or null", retryable=False)
    if not isinstance(data["mentions"], list):
        raise FactExtractionError("mentions must be an array", retryable=False)
    if not isinstance(data["confidence"], (int, float)):
        raise FactExtractionError("confidence must be a number", retryable=False)
    if not isinstance(data["evidence_spans"], list):
        raise FactExtractionError("evidence_spans must be an array", retryable=False)

    return FactPayload(
        assertion=data["assertion"],
        valid_at=data["validAt"],
        invalid_at=data["invalidAt"],
        mentions=[str(m) for m in data["mentions"]],
        confidence=float(data["confidence"]),
        evidence_spans=list(data["evidence_spans"]),
    )
