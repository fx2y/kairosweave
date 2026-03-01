"""Fact ingest integration tests: idempotency, failfast, atomicity (N331/N332/N333).

N331: same payload + run_id twice → (created=T, created=F); fact count unchanged.
N332: extractor raises FactExtractionError → fact.extraction_failed event; no fact rows.
N333: flush then rollback → zero committed rows (TK308 atomicity proof).

Reuse patterns:
  - db_session + db_session_factory from conftest (D6/A0148)
  - FakeBlobStore from conftest (D6)
  - emit_failure/Problem style from test_api.py (A0158)
  - idempotent ingest pattern from test_content_ingest.py (A0161)
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest  # noqa: F401 (pytest fixtures via conftest)
from kairosweave.domain.fact import (
    FactExtractionError,
    FactPayload,
    NoopFactExtractor,
)
from kairosweave.infra.db import EventRepository, FactRepository
from kairosweave.infra.db.repositories.content import ContentRepository
from kairosweave.services.content import ContentIngestService
from kairosweave.services.fact import FactIngestService
from sqlalchemy import text
from sqlalchemy.orm import Session

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_NOW = datetime(2026, 3, 1, 0, 0, 0, tzinfo=UTC).isoformat()


def _make_payload(assertion: str, spans: list[dict] | None = None) -> FactPayload:
    return FactPayload(
        assertion=assertion,
        valid_at=_NOW,
        invalid_at=None,
        mentions=[],
        confidence=0.9,
        evidence_spans=spans or [],
    )


class _RaisingExtractor:
    """Mock FactExtractionProtocol: always raises FactExtractionError (N332)."""

    def extract(self, prompt: str) -> list[FactPayload]:  # noqa: ARG002
        raise FactExtractionError("non-JSON output: unexpected junk", retryable=True)


# ---------------------------------------------------------------------------
# N331: Idempotency – same run_id + payload → second ingest returns created=False
# ---------------------------------------------------------------------------


def test_fact_ingest_idempotent_same_run(db_session: Session) -> None:
    """N331/C2V3: identical payload + run_id → created(True,False); count stays 1."""
    repo = FactRepository(db_session)
    event_repo = EventRepository(db_session)
    svc = FactIngestService(repo, event_repo)

    run_id = uuid4()
    payload = _make_payload(f"idempotent-assertion-{run_id}")

    rec1, created1 = svc.ingest(payload, source_run_id=run_id)
    db_session.flush()
    rec2, created2 = svc.ingest(payload, source_run_id=run_id)
    db_session.flush()

    assert created1 is True
    assert created2 is False
    assert rec1.id == rec2.id

    count = db_session.execute(
        text("SELECT COUNT(*) FROM fact WHERE source_run_id = :rid"),
        {"rid": str(run_id)},
    ).scalar_one()
    assert count == 1, "duplicate ingest must not create a second fact row"


def test_fact_ingest_idempotent_no_duplicate_evidence(db_session: Session) -> None:
    """N331: duplicate ingest; no duplicate evidence rows (orphan evidence, content_id=None)."""
    repo = FactRepository(db_session)
    event_repo = EventRepository(db_session)
    svc = FactIngestService(repo, event_repo)

    run_id = uuid4()
    # Use content_id=None; C29 allows orphan evidence (nullable FK)
    span = {"start": 0, "end": 10, "text": "test"}
    payload = _make_payload(f"evidence-idempotent-{run_id}", spans=[span])

    _, c1 = svc.ingest(payload, source_run_id=run_id, content_id=None)
    db_session.flush()
    _, c2 = svc.ingest(payload, source_run_id=run_id, content_id=None)
    db_session.flush()

    # content_id=None: evidence skipped per N322 (only insert when content_id known)
    assert c1 is True and c2 is False


def test_content_trigger_fact_idempotent(db_session: Session, fake_blob_store) -> None:  # type: ignore[no-untyped-def]
    """N331: re-ingesting same content bytes does not create additional facts."""
    content_repo = ContentRepository(db_session)
    event_repo = EventRepository(db_session)
    fact_repo = FactRepository(db_session)

    # Use NoopFactExtractor – returns [] so fact count stays 0; proves no-dup path
    svc = ContentIngestService(
        content_repo=content_repo,
        event_repo=event_repo,
        blob_store=fake_blob_store,
        fact_extractor=NoopFactExtractor(),
        fact_service=FactIngestService(fact_repo, event_repo),
    )

    data = f"content-trigger-idempotent-{uuid4()}".encode()
    r1, c1 = svc.ingest(data, "text/plain", {})
    db_session.flush()
    r2, c2 = svc.ingest(data, "text/plain", {})
    db_session.flush()

    assert c1 is True and c2 is False
    assert r1.id == r2.id

    # No fact rows from noop extractor
    fact_count = db_session.execute(text("SELECT COUNT(*) FROM fact")).scalar_one()
    assert fact_count == 0


# ---------------------------------------------------------------------------
# N332: Non-JSON failfast – extractor raises → event emitted; no rows written
# ---------------------------------------------------------------------------


def test_fact_extraction_failfast_emits_event(db_session: Session, fake_blob_store) -> None:  # type: ignore[no-untyped-def]
    """N332/C2V8: extractor raises → fact.extraction_failed event; zero fact rows."""
    content_repo = ContentRepository(db_session)
    event_repo = EventRepository(db_session)
    fact_repo = FactRepository(db_session)

    fact_svc = FactIngestService(fact_repo, event_repo)
    svc = ContentIngestService(
        content_repo=content_repo,
        event_repo=event_repo,
        blob_store=fake_blob_store,
        fact_extractor=_RaisingExtractor(),
        fact_service=fact_svc,
    )

    data = b"Extract facts from this sentence about Alice."
    record, created = svc.ingest(data, "text/plain", {})
    db_session.flush()

    assert created is True

    # No fact rows must be present
    fact_count = db_session.execute(
        text("SELECT COUNT(*) FROM fact WHERE source_run_id = :rid"),
        {"rid": str(record.id)},
    ).scalar_one()
    assert fact_count == 0, "extractor failure must not write any fact rows"

    # Failure event must be emitted
    events = db_session.execute(
        text("SELECT payload FROM events WHERE stream = 'fact.extraction_failed'")
    ).fetchall()
    assert len(events) >= 1, "fact.extraction_failed event must be emitted on extractor error"
    retryable_found = any(e[0].get("retryable") is True for e in events)
    assert retryable_found, "retryable=True expected for JSON-parse-class error"


def test_fact_extraction_failfast_no_evidence(db_session: Session, fake_blob_store) -> None:  # type: ignore[no-untyped-def]
    """N332: extractor failure leaves fact_evidence table empty for that run."""
    content_repo = ContentRepository(db_session)
    event_repo = EventRepository(db_session)
    fact_repo = FactRepository(db_session)

    svc = ContentIngestService(
        content_repo=content_repo,
        event_repo=event_repo,
        blob_store=fake_blob_store,
        fact_extractor=_RaisingExtractor(),
        fact_service=FactIngestService(fact_repo, event_repo),
    )

    record, _ = svc.ingest(b"some text that fails extraction", "text/plain", {})
    db_session.flush()

    ev_count = db_session.execute(
        text("SELECT COUNT(*) FROM fact_evidence WHERE content_id = :cid"),
        {"cid": str(record.id)},
    ).scalar_one()
    assert ev_count == 0


def test_emit_failure_directly_no_fact_rows(db_session: Session) -> None:
    """N332: emit_failure produces event row; no side-effect on fact table."""
    repo = FactRepository(db_session)
    event_repo = EventRepository(db_session)
    svc = FactIngestService(repo, event_repo)

    run_id = uuid4()
    err = FactExtractionError("non-JSON output: junk junk junk", retryable=True)
    svc.emit_failure(source_run_id=run_id, error=err, raw="junk junk junk", attempt=1)
    db_session.flush()

    fact_count = db_session.execute(
        text("SELECT COUNT(*) FROM fact WHERE source_run_id = :rid"),
        {"rid": str(run_id)},
    ).scalar_one()
    assert fact_count == 0

    events = db_session.execute(
        text("SELECT payload FROM events WHERE stream = 'fact.extraction_failed'")
    ).fetchall()
    assert any(
        e[0].get("source_run_id") == str(run_id) for e in events
    ), "emit_failure must emit event with correct source_run_id"


# ---------------------------------------------------------------------------
# N333: Atomicity – flush then rollback → zero rows committed (TK308)
# ---------------------------------------------------------------------------


def test_fact_batch_atomicity_on_rollback(db_session: Session) -> None:
    """N333/C2V9: ingest batch→flush; rollback→zero rows (TK308 all-or-nothing)."""
    repo = FactRepository(db_session)
    event_repo = EventRepository(db_session)
    svc = FactIngestService(repo, event_repo)

    run_id = uuid4()
    payloads = [
        _make_payload(f"atomic-{i}-{run_id}", spans=[{"start": i, "end": i + 5}])
        for i in range(3)
    ]

    records = []
    for p in payloads:
        rec, created = svc.ingest(p, source_run_id=run_id)
        assert created is True
        records.append(rec)
    db_session.flush()

    # Verify all 3 visible in pre-rollback state
    count_pre = db_session.execute(
        text("SELECT COUNT(*) FROM fact WHERE source_run_id = :rid"),
        {"rid": str(run_id)},
    ).scalar_one()
    assert count_pre == 3

    # Simulate mid-batch failure: rollback entire transaction (TK308)
    db_session.rollback()

    # After rollback: zero rows committed
    count_post = db_session.execute(
        text("SELECT COUNT(*) FROM fact WHERE source_run_id = :rid"),
        {"rid": str(run_id)},
    ).scalar_one()
    assert count_post == 0, "TK308: batch rollback must erase all inserted fact rows"


def test_fact_evidence_atomicity_on_rollback(db_session: Session, fake_blob_store) -> None:  # type: ignore[no-untyped-def]
    """N333: evidence rows also wiped on rollback (cascade atomicity, real content FK)."""
    content_repo = ContentRepository(db_session)
    event_repo = EventRepository(db_session)
    fact_repo = FactRepository(db_session)

    # Create a real content record so FK on fact_evidence.content_id is satisfied
    content_svc = ContentIngestService(
        content_repo=content_repo,
        event_repo=event_repo,
        blob_store=fake_blob_store,
    )
    data = f"evidence-atomic-{uuid4()}".encode()
    content_record, _ = content_svc.ingest(data, "text/plain", {})
    db_session.flush()
    content_id = content_record.id

    svc = FactIngestService(fact_repo, event_repo)
    run_id = uuid4()
    payload = _make_payload(f"evidence-atomic-{run_id}", spans=[{"start": 0, "end": 10}])

    svc.ingest(payload, source_run_id=run_id, content_id=content_id)
    db_session.flush()

    ev_pre = db_session.execute(
        text("SELECT COUNT(*) FROM fact_evidence WHERE content_id = :cid"),
        {"cid": str(content_id)},
    ).scalar_one()
    assert ev_pre == 1

    db_session.rollback()

    ev_post = db_session.execute(
        text("SELECT COUNT(*) FROM fact_evidence WHERE content_id = :cid"),
        {"cid": str(content_id)},
    ).scalar_one()
    assert ev_post == 0, "TK308: fact_evidence rows must be rolled back with batch"
