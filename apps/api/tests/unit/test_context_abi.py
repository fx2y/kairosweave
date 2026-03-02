"""Unit tests: citation guard + cursor codec (N614/N615/C3V3/C3V4)."""

from __future__ import annotations

import base64
import json

import pytest
from kairosweave.domain.citation import guard_evidence, is_cited, validate_evidence_item
from kairosweave.domain.cursor import after_cursor, dec_cursor, enc_cursor

# ---------------------------------------------------------------------------
# N614: Citation guard (C3V4)
# ---------------------------------------------------------------------------


def test_cited_item_passes() -> None:
    item = {"content_id": "abc", "span": {"start": 0, "end": 10}, "strength": 1.0}
    assert is_cited(item) is True


def test_orphan_missing_content_id_fails() -> None:
    assert is_cited({"span": {"start": 0, "end": 5}}) is False


def test_orphan_missing_span_fails() -> None:
    assert is_cited({"content_id": "abc", "span": {}}) is False


def test_guard_evidence_strips_orphans() -> None:
    items = [
        {"content_id": "abc", "span": {"start": 0, "end": 5}, "strength": 1.0},
        {"content_id": None, "span": {"start": 0, "end": 5}},  # no content_id
        {"content_id": "def"},  # no span
        {"content_id": "ghi", "span": {"start": 1, "end": 3}, "strength": 0.9},
    ]
    result = guard_evidence(items)
    assert len(result) == 2
    assert result[0]["content_id"] == "abc"
    assert result[1]["content_id"] == "ghi"


def test_guard_evidence_empty_input() -> None:
    assert guard_evidence([]) == []


def test_validate_evidence_item_raises_on_missing_content_id() -> None:
    with pytest.raises(ValueError, match="content_id"):
        validate_evidence_item({"span": {"start": 0, "end": 5}})


def test_validate_evidence_item_raises_on_missing_span() -> None:
    with pytest.raises(ValueError, match="span"):
        validate_evidence_item({"content_id": "abc"})


def test_validate_evidence_item_passes_for_cited() -> None:
    validate_evidence_item({"content_id": "abc", "span": {"start": 0, "end": 5}})


# ---------------------------------------------------------------------------
# N615: Cursor codec (C3V3/TK311)
# ---------------------------------------------------------------------------


def test_enc_dec_cursor_roundtrip() -> None:
    """Encode + decode must be identity (TK311)."""
    from uuid import uuid4

    fid = uuid4()
    score, upper_ts = 0.87, 1735689600.0
    token = enc_cursor(score, upper_ts, fid)
    s2, u2, id2 = dec_cursor(token)
    assert abs(s2 - score) < 1e-9
    assert u2 is not None and abs(u2 - upper_ts) < 1e-3
    assert id2 == str(fid)


def test_enc_dec_cursor_none_upper_ts() -> None:
    """None upper_ts (open-ended fact) must roundtrip as None."""
    from uuid import uuid4

    token = enc_cursor(0.5, None, uuid4())
    _, u2, _ = dec_cursor(token)
    assert u2 is None


def test_dec_cursor_malformed_raises() -> None:
    with pytest.raises(ValueError):
        dec_cursor("not-a-valid-cursor!!")


def test_dec_cursor_wrong_arity_raises() -> None:
    bad = base64.urlsafe_b64encode(json.dumps([1.0, 2.0]).encode()).decode()
    with pytest.raises(ValueError):
        dec_cursor(bad)


def test_after_cursor_sorts_lower_score_after() -> None:
    """Row with lower score should be after cursor with higher score."""
    assert after_cursor(0.5, 100.0, "aaa", 0.8, 100.0, "aaa") is True


def test_after_cursor_equal_score_sorts_by_upper_ts() -> None:
    """Equal score: row with lower upper_ts is after cursor with higher upper_ts."""
    assert after_cursor(0.8, 50.0, "aaa", 0.8, 100.0, "aaa") is True


def test_after_cursor_equal_score_ts_sorts_by_id() -> None:
    """Equal score+ts: alphabetically later id is after cursor."""
    assert after_cursor(0.8, 100.0, "bbb", 0.8, 100.0, "aaa") is True


def test_after_cursor_same_row_is_not_after() -> None:
    """Row identical to cursor is not after it (strict inequality)."""
    assert after_cursor(0.8, 100.0, "aaa", 0.8, 100.0, "aaa") is False


def test_after_cursor_none_upper_ts_sorts_last() -> None:
    """None upper_ts (open-ended) sorts after any bounded fact at same score."""
    # cursor has upper_ts=50.0; row has None → row sorts after cursor
    assert after_cursor(0.5, None, "aaa", 0.5, 50.0, "aaa") is True
    # cursor has None; row has 50.0 → row sorts before cursor
    assert after_cursor(0.5, 50.0, "aaa", 0.5, None, "aaa") is False
