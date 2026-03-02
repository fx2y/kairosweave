"""Evidence FK integrity tests (N423/C2V5).

Proves fact_evidence.fact_id → fact (FK CASCADE) and
fact_evidence.content_id → content (FK) hold at DB + runtime level.

Schema note (C29/D50): content_id in PK → NOT NULL enforced by PG (PK implies NOT NULL).
Service skips evidence when content_id is None (D50); all DB rows have non-null content_id.

Covers:
  - Valid evidence with both fact_id + content_id (FK roundtrip)
  - Invalid fact_id → IntegrityError (FK)
  - Invalid content_id → IntegrityError (FK)
  - Invariant scan: all existing rows reference valid fact.id
  - Invariant scan: non-null content_id rows reference valid content.id
  - Cascade delete: deleting fact removes all linked evidence rows

Reuse: db_session from conftest (D6/A0148); _insert_content mirrors A0160 anchor.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime

import pytest
from kairosweave.infra.db.repositories.fact import FactRepository
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BASE_TS = datetime(2026, 1, 1, tzinfo=UTC)
_FAR_TS = datetime(2099, 1, 1, tzinfo=UTC)


def _insert_fact(repo: FactRepository, tag: str) -> object:
    h = hashlib.sha256(tag.encode()).digest()
    record, _ = repo.insert_fact(
        assertion=tag,
        norm_hash=h,
        status="raw",
        valid_range_lower=_BASE_TS,
        valid_range_upper=_FAR_TS,
        source_run_id=uuid.uuid4(),
        confidence=0.9,
    )
    return record


def _insert_content(session: Session, tag: str) -> object:
    """Insert minimal content row directly (mirrors _ingest anchor A0160, skips blob store)."""
    sha = hashlib.sha256(tag.encode()).hexdigest()
    session.execute(
        text(
            "INSERT INTO content(sha256, media_type, bytes, s3_key)"
            " VALUES (:sha, 'text/plain', :b, :key)"
            " ON CONFLICT (sha256) DO NOTHING"
        ),
        {"sha": sha, "b": len(tag), "key": f"test/{sha}"},
    )
    return session.execute(
        text("SELECT id FROM content WHERE sha256 = :sha"), {"sha": sha}
    ).scalar_one()


def _span(i: int = 0) -> dict:
    return {"start": i, "end": i + 5, "text": f"span-{i}"}


def _insert_evidence_raw(session: Session, fact_id: object, content_id: object, span: dict) -> None:
    session.execute(
        text(
            "INSERT INTO fact_evidence(fact_id, content_id, span, strength)"
            " VALUES (:fid, :cid, CAST(:span AS jsonb), 1.0)"
            " ON CONFLICT (fact_id, content_id, span) DO NOTHING"
        ),
        {"fid": str(fact_id), "cid": str(content_id), "span": json.dumps(span)},
    )


# ---------------------------------------------------------------------------
# N423-A: valid evidence with both FKs present
# ---------------------------------------------------------------------------


def test_evidence_fact_and_content_roundtrip(db_session: Session) -> None:
    """N423/C2V5: evidence with fact_id + content_id → valid FK roundtrip."""
    repo = FactRepository(db_session)
    fact = _insert_fact(repo, f"fk-both-{uuid.uuid4()}")
    content_id = _insert_content(db_session, f"fk-content-{uuid.uuid4()}")
    db_session.flush()

    repo.insert_evidence(fact_id=fact.id, content_id=content_id, span=_span(1))
    db_session.flush()

    rows = db_session.execute(
        text(
            "SELECT fact_id, content_id FROM fact_evidence"
            " WHERE fact_id = :fid AND content_id = :cid"
        ),
        {"fid": str(fact.id), "cid": str(content_id)},
    ).fetchall()
    assert len(rows) == 1, "evidence with both FK cols must round-trip successfully"


# ---------------------------------------------------------------------------
# N423-B: invalid fact_id → FK violation
# ---------------------------------------------------------------------------


def test_evidence_invalid_fact_id_rejected(db_session: Session) -> None:
    """N423/C2V5: evidence referencing non-existent fact.id → IntegrityError (FK)."""
    ghost_fact_id = uuid.uuid4()
    content_id = _insert_content(db_session, f"fk-ghost-fact-content-{uuid.uuid4()}")
    db_session.flush()
    with pytest.raises(IntegrityError):
        _insert_evidence_raw(db_session, ghost_fact_id, content_id, _span(2))
        db_session.flush()


# ---------------------------------------------------------------------------
# N423-C: invalid content_id → FK violation
# ---------------------------------------------------------------------------


def test_evidence_invalid_content_id_rejected(db_session: Session) -> None:
    """N423/C2V5: evidence referencing non-existent content.id → IntegrityError (FK)."""
    repo = FactRepository(db_session)
    fact = _insert_fact(repo, f"fk-ghost-content-{uuid.uuid4()}")
    ghost_content_id = uuid.uuid4()
    db_session.flush()
    with pytest.raises(IntegrityError):
        _insert_evidence_raw(db_session, fact.id, ghost_content_id, _span(3))
        db_session.flush()


# ---------------------------------------------------------------------------
# N423-D: invariant scan – all existing evidence rows have valid FK targets
# ---------------------------------------------------------------------------


def test_all_evidence_fact_ids_valid(db_session: Session) -> None:
    """N423/C2V5: no orphan evidence rows (fact_id FK broken) anywhere in DB."""
    orphans = db_session.execute(
        text(
            "SELECT COUNT(*) FROM fact_evidence e"
            " WHERE NOT EXISTS (SELECT 1 FROM fact f WHERE f.id = e.fact_id)"
        )
    ).scalar_one()
    assert orphans == 0, f"found {orphans} fact_evidence rows with invalid fact_id"


def test_all_evidence_content_ids_valid(db_session: Session) -> None:
    """N423/C2V5: non-null content_id evidence rows all point to existing content rows."""
    orphans = db_session.execute(
        text(
            "SELECT COUNT(*) FROM fact_evidence e"
            " WHERE e.content_id IS NOT NULL"
            "   AND NOT EXISTS (SELECT 1 FROM content c WHERE c.id = e.content_id)"
        )
    ).scalar_one()
    assert orphans == 0, f"found {orphans} fact_evidence rows with invalid content_id"


# ---------------------------------------------------------------------------
# N423-E: cascade delete – fact deletion removes its evidence rows
# ---------------------------------------------------------------------------


def test_evidence_cascade_deleted_with_fact(db_session: Session) -> None:
    """N423/C2V5: DELETE fact → CASCADE removes all linked fact_evidence rows."""
    repo = FactRepository(db_session)
    fact = _insert_fact(repo, f"cascade-{uuid.uuid4()}")
    content_id = _insert_content(db_session, f"cascade-content-{uuid.uuid4()}")
    db_session.flush()

    _insert_evidence_raw(db_session, fact.id, content_id, _span(10))
    _insert_evidence_raw(db_session, fact.id, content_id, _span(11))
    db_session.flush()

    pre_count = db_session.execute(
        text("SELECT COUNT(*) FROM fact_evidence WHERE fact_id = :fid"),
        {"fid": str(fact.id)},
    ).scalar_one()
    assert pre_count == 2, "expected 2 evidence rows before cascade"

    db_session.execute(text("DELETE FROM fact WHERE id = :fid"), {"fid": str(fact.id)})
    db_session.flush()

    post_count = db_session.execute(
        text("SELECT COUNT(*) FROM fact_evidence WHERE fact_id = :fid"),
        {"fid": str(fact.id)},
    ).scalar_one()
    assert post_count == 0, "fact deletion must cascade-delete all evidence rows"
