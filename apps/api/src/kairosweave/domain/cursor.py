"""Stable cursor codec for hybrid query pagination (N615/ST318/ST319/TK311).

Cursor tuple: (score: float, upper_ts: float|None, fact_id: str).
Encodes exact sort keys from find_hybrid ORDER BY:
  score DESC, upper(valid_range) DESC NULLS LAST, id ASC (TK306).

Invariant: cursor key == order key tuple (TK311).
upper_ts=None for open-ended facts (NULLS LAST in DESC → sorts after bounded facts).
"""

from __future__ import annotations

import base64
import json
from typing import Any
from uuid import UUID


def enc_cursor(score: float, upper_ts: float | None, fact_id: UUID | str) -> str:
    """Encode (score, upper_ts, fact_id) → URL-safe base64 JSON (ST318)."""
    payload = [score, upper_ts, str(fact_id)]
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()


def dec_cursor(cursor: str) -> tuple[float, float | None, str]:
    """Decode cursor → (score, upper_ts, fact_id). Raises ValueError on malformed input."""
    try:
        raw = base64.urlsafe_b64decode(cursor.encode())
        parts = json.loads(raw)
        if not isinstance(parts, list) or len(parts) != 3:
            raise ValueError("cursor must encode a 3-element list")
        score, upper_ts, fact_id = parts
        if not isinstance(score, (int, float)):
            raise ValueError("cursor score must be numeric")
        if upper_ts is not None and not isinstance(upper_ts, (int, float)):
            raise ValueError("cursor upper_ts must be numeric or null")
        if not isinstance(fact_id, str):
            raise ValueError("cursor fact_id must be a string")
        return float(score), float(upper_ts) if upper_ts is not None else None, fact_id
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as exc:
        raise ValueError(f"invalid cursor: {exc}") from exc


def cursor_predicate_params(
    score: float, upper_ts: float | None, fact_id: str
) -> dict[str, Any]:
    """Return bind params for the stable cursor WHERE predicate (ST319).

    Tuple ordering matches ORDER BY: score DESC, upper_ts DESC NULLS LAST, id ASC.
    Application-layer implementation since SQL tuple comparison with NULLs is non-trivial.
    Caller applies: keep rows where _sort_key(row) > cursor_sort_key.
    """
    return {"cur_score": score, "cur_upper_ts": upper_ts, "cur_id": fact_id}


def after_cursor(
    row_score: float,
    row_upper_ts: float | None,
    row_id: str,
    cur_score: float,
    cur_upper_ts: float | None,
    cur_id: str,
) -> bool:
    """Return True iff row comes strictly after cursor in sort order (ST319).

    Sort: score DESC, upper_ts DESC NULLS LAST, id ASC.
    None upper_ts sorts last (open-ended facts appear after bounded in DESC order).
    """
    def _upper_key(ts: float | None) -> float:
        return ts if ts is not None else float("-inf")

    row_key = (-row_score, -_upper_key(row_upper_ts), row_id)
    cur_key = (-cur_score, -_upper_key(cur_upper_ts), cur_id)
    return row_key > cur_key
