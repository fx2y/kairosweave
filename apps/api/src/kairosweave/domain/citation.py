"""Citation-only guard for bundle evidence serialization (N614/TK310/C3V4).

Invariant: every evidence item in a bundle must have content_id + span.
Items lacking either field are stripped (not raised) to avoid breaking pagination.
Naked text fields (no pointer backing) are rejected by validate_evidence_item.

TK310: Bundle text must be pointer-backed. Returning synthetic evidence text
without content_id/span is forbidden; serializer must reject/strip unbacked text.
"""

from __future__ import annotations

from typing import Any


def is_cited(item: dict[str, Any]) -> bool:
    """Return True iff evidence item has non-None content_id and non-empty span."""
    return bool(item.get("content_id")) and bool(item.get("span"))


def guard_evidence(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip any evidence item lacking content_id+span (N614/C3V4).

    Orphan items (text without pointer backing) are silently dropped.
    Returns only citation-backed items.
    """
    return [it for it in items if is_cited(it)]


def validate_evidence_item(item: dict[str, Any]) -> None:
    """Raise ValueError if item is not citation-backed (strict mode for testing)."""
    if not item.get("content_id"):
        raise ValueError(f"evidence item missing content_id: {item!r}")
    if not item.get("span"):
        raise ValueError(f"evidence item missing span: {item!r}")
