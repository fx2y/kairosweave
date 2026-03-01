"""Fact canonicalization + deterministic hash (N312/ST307).

norm_fact: lowercase/trim/collapse-ws assertion; dedupe+sort mentions;
           sort evidence_spans by (start, end); sanitize all string values.
fact_hash: sha256 of canonical JSON bytes → stable dedup key for ON CONFLICT.

Reuse pattern: sanitize_json from domain.sanitize (D36/D26 boy-scout extract).
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from kairosweave.domain.fact import FactPayload
from kairosweave.domain.sanitize import sanitize_json


def norm_fact(payload: FactPayload) -> dict[str, Any]:
    """Canonical representation of a FactPayload (N312/ST307).

    Rules:
      - assertion: lowercase, trim edges, collapse internal whitespace runs
      - mentions: dedupe + lexicographic sort
      - evidence_spans: sort by (start, end) keys; sanitize strings inside
      - confidence: pass-through float
    """
    assertion = re.sub(r"\s+", " ", payload.assertion.strip().lower())
    mentions = sorted(set(payload.mentions))
    spans = sorted(
        [sanitize_json(s) for s in payload.evidence_spans],
        key=lambda s: (s.get("start", 0), s.get("end", 0)) if isinstance(s, dict) else (0, 0),
    )
    return {
        "assertion": assertion,
        "validAt": payload.valid_at,
        "invalidAt": payload.invalid_at,
        "mentions": mentions,
        "confidence": payload.confidence,
        "evidence_spans": spans,
    }


def fact_hash(payload: FactPayload) -> bytes:
    """sha256 of canonical JSON bytes → stable idempotency key (N312/ST307).

    Same semantic fact always yields same bytes regardless of whitespace/order.
    Used as norm_hash column in fact table for ON CONFLICT (source_run_id, norm_hash).
    """
    canonical = norm_fact(payload)
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(blob).digest()
