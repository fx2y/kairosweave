"""Mention extraction domain: types, extractor protocol, and deterministic regex extractor.

N511: pure-function regex extractor (emails/urls → span candidates).
N512: Extractor Protocol + NoopExtractor for composable pipeline extension.
TK13: extraction baseline is a pure function – no network/LLM in deterministic path.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

# S80 / ST13: deterministic regex patterns
EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
URL = re.compile(r"https?://\S+")

# Fixed confidence constants for each deterministic method
CONFIDENCE_EMAIL = 1.0
CONFIDENCE_URL = 0.95


@dataclass(frozen=True, slots=True)
class MentionCandidate:
    """A single extracted surface mention.

    span_start/span_end: byte offsets in the source text.
    entity_type: Schema.org @type for entity resolution.
    entity_props: props to pass to EntityCommandService.create_or_resolve.
    method: "deterministic" or "llm".
    confidence: fixed float in [0, 1].
    """

    span_start: int
    span_end: int
    surface: str
    entity_type: str
    entity_props: dict[str, Any]
    method: str
    confidence: float


@runtime_checkable
class ExtractorProtocol(Protocol):
    """Composable extractor interface (N512).

    Any class with this signature can be used in the mention pipeline.
    """

    def extract(self, text: str) -> list[MentionCandidate]:
        """Return all candidates found in text; must be pure (no side-effects)."""
        ...


class RegexExtractor:
    """Deterministic baseline extractor: emails → Person, URLs → Organization (N511 / ST13).

    TK13: pure function – identical input yields byte-identical output.
    """

    def extract(self, text: str) -> list[MentionCandidate]:
        """Extract email and URL spans; return in scan order (span_start asc)."""
        candidates: list[MentionCandidate] = []
        for m in EMAIL.finditer(text):
            candidates.append(
                MentionCandidate(
                    span_start=m.start(),
                    span_end=m.end(),
                    surface=m.group(),
                    entity_type="Person",
                    entity_props={"email": m.group().strip().lower()},
                    method="deterministic",
                    confidence=CONFIDENCE_EMAIL,
                )
            )
        for m in URL.finditer(text):
            candidates.append(
                MentionCandidate(
                    span_start=m.start(),
                    span_end=m.end(),
                    surface=m.group(),
                    entity_type="Organization",
                    entity_props={"url": m.group().strip().lower().rstrip("/")},
                    method="deterministic",
                    confidence=CONFIDENCE_URL,
                )
            )
        candidates.sort(key=lambda c: (c.span_start, c.span_end))
        return candidates


class NoopExtractor:
    """S82 / N512: mock adapter for local/test runs where LLM is unavailable.

    Parses the JSON contract schema but always returns empty list.
    In production this would be replaced by a real LLM adapter.
    """

    def extract(self, text: str) -> list[MentionCandidate]:  # noqa: ARG002
        """Return empty list; complies with ExtractorProtocol interface."""
        return []
