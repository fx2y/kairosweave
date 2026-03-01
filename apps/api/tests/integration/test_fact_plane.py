"""Fact plane integration tests: temporal [) semantics, ordering, index regression (N223).

Covers:
  - Half-open [lower, upper) range: inclusive at lower, exclusive at upper.
  - list_as_of deterministic ordering by created_at, id.
  - EXPLAIN with enable_seqscan=off verifies GiST index on valid_range.
  - EXPLAIN with enable_seqscan=off verifies GIN index on fts column.

Reuse pattern: db_session + db_session_factory fixtures from conftest.
Index-EXPLAIN pattern mirrors test_trigram_index_in_explain (test_entity.py).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from kairosweave.infra.db.repositories.fact import FactRepository
from sqlalchemy import text
from sqlalchemy.orm import Session

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_RUN = uuid.uuid4()


def _insert(
    repo: FactRepository,
    assertion: str,
    lower: datetime,
    upper: datetime | None = None,
    run: uuid.UUID | None = None,
) -> object:
    import hashlib

    h = hashlib.sha256(assertion.encode()).digest()
    record, _ = repo.insert_fact(
        assertion=assertion,
        norm_hash=h,
        status="raw",
        valid_range_lower=lower,
        valid_range_upper=upper,
        source_run_id=run or _RUN,
        confidence=0.9,
    )
    return record


# ---------------------------------------------------------------------------
# N223-A: half-open [lower, upper) range semantics
# ---------------------------------------------------------------------------


def test_lower_bound_inclusive(db_session: Session) -> None:
    """At valid_range lower bound ts → fact IS returned (inclusive [)."""
    repo = FactRepository(db_session)
    lower = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    upper = datetime(2026, 6, 1, 0, 0, 0, tzinfo=UTC)
    rec = _insert(repo, "half-open-lower", lower, upper, uuid.uuid4())
    db_session.flush()

    hits = repo.list_as_of(lower)
    assert any(r.id == rec.id for r in hits), "lower bound must be inclusive"


def test_upper_bound_exclusive(db_session: Session) -> None:
    """At valid_range upper bound ts → fact is NOT returned (exclusive [)."""
    repo = FactRepository(db_session)
    lower = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    upper = datetime(2026, 6, 1, 0, 0, 0, tzinfo=UTC)
    rec = _insert(repo, "half-open-upper", lower, upper, uuid.uuid4())
    db_session.flush()

    hits = repo.list_as_of(upper)
    assert all(r.id != rec.id for r in hits), "upper bound must be exclusive"


def test_midpoint_included(db_session: Session) -> None:
    """ts strictly inside [lower, upper) → fact IS returned."""
    repo = FactRepository(db_session)
    lower = datetime(2026, 1, 1, tzinfo=UTC)
    upper = datetime(2026, 12, 31, tzinfo=UTC)
    mid = datetime(2026, 6, 15, tzinfo=UTC)
    rec = _insert(repo, "half-open-mid", lower, upper, uuid.uuid4())
    db_session.flush()

    hits = repo.list_as_of(mid)
    assert any(r.id == rec.id for r in hits), "midpoint must be included"


def test_open_upper_always_included(db_session: Session) -> None:
    """valid_range with NULL upper bound → fact visible at any future ts."""
    repo = FactRepository(db_session)
    lower = datetime(2026, 1, 1, tzinfo=UTC)
    far_future = datetime(2099, 1, 1, tzinfo=UTC)
    rec = _insert(repo, "open-upper-bound", lower, None, uuid.uuid4())
    db_session.flush()

    hits = repo.list_as_of(far_future)
    assert any(r.id == rec.id for r in hits), "open-upper fact must be visible at any future ts"


# ---------------------------------------------------------------------------
# N223-B: deterministic as_of ordering
# ---------------------------------------------------------------------------


def test_list_as_of_ordering_is_stable(db_session: Session) -> None:
    """list_as_of must return facts in created_at, id order (no non-deterministic ties)."""
    repo = FactRepository(db_session)
    lower = datetime(2026, 3, 1, tzinfo=UTC)
    run = uuid.uuid4()
    rec_a = _insert(repo, f"ordering-a-{run}", lower, None, uuid.uuid4())
    rec_b = _insert(repo, f"ordering-b-{run}", lower, None, uuid.uuid4())
    db_session.flush()

    hits = repo.list_as_of(lower)
    ids = [r.id for r in hits if r.id in {rec_a.id, rec_b.id}]
    assert ids == sorted(ids, key=str), "list_as_of must produce stable id ordering"


# ---------------------------------------------------------------------------
# N223-C: GiST index regression (EXPLAIN path)
# ---------------------------------------------------------------------------


def test_gist_index_in_explain_for_valid_range(db_session: Session) -> None:
    """EXPLAIN for valid_range @> ts with seqscan=off must reference fact_time_gist index."""
    db_session.execute(text("SET enable_seqscan = off"))
    plan = db_session.execute(
        text(
            "EXPLAIN SELECT id FROM fact"
            " WHERE valid_range @> CAST('2026-01-01T00:00:00+00:00' AS timestamptz)"
        )
    ).fetchall()
    plan_text = " ".join(str(r[0]) for r in plan)
    assert "fact_time_gist" in plan_text, f"GiST index regression detected: {plan_text}"


# ---------------------------------------------------------------------------
# N223-D: GIN index regression (EXPLAIN path)
# ---------------------------------------------------------------------------


def test_gin_index_in_explain_for_fts(db_session: Session) -> None:
    """EXPLAIN for fts @@ query with seqscan=off must reference fact_fts_gin index."""
    db_session.execute(text("SET enable_seqscan = off"))
    plan = db_session.execute(
        text("EXPLAIN SELECT id FROM fact WHERE fts @@ to_tsquery('english', 'assertion')")
    ).fetchall()
    plan_text = " ".join(str(r[0]) for r in plan)
    assert "fact_fts_gin" in plan_text, f"GIN index regression detected: {plan_text}"
