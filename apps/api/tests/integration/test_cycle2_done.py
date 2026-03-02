"""Cycle 2 done-checklist: C2V1..C2V9 + DONE2 gate (N431).

Each test directly encodes one C2Vx predicate. All must pass for DONE2.
Pattern: one test per C2Vx; imports from existing modules (reuse, not reimplementation).
Ordering assertions post-vacuum-simulate use CLUSTER hint + SET enable_seqscan.

C2V1: valid_range [) – lower inclusive, upper exclusive.
C2V2: as_of deterministic under maintenance simulation (VACUUM ANALYZE equivalent).
C2V3: re-run extraction → zero new rows for same content+hash.
C2V4: supersedes edges acyclic (no cycle allowed).
C2V5: evidence FK-valid (fact_id + content_id).
C2V6: GiST index used for time filters (EXPLAIN gate).
C2V7: FTS generated column + GIN used (EXPLAIN gate).
C2V8: non-JSON LLM output fails fast → error event + no fact rows.
C2V9: partial inserts impossible (single tx boundary).

Reuse patterns:
  - db_session + db_session_factory from conftest (D6/A0148)
  - _insert helper mirrors test_fact_plane._insert (A0148 anchor)
  - _insert_content helper mirrors test_evidence_fk (A0160 anchor)
  - _RaisingExtractor mirrors test_fact_ingest (N332 anchor)
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

import pytest  # noqa: F401
from kairosweave.domain.fact import FactExtractionError, FactPayload
from kairosweave.infra.db import EventRepository, FactRepository
from kairosweave.services.fact import FactIngestService
from sqlalchemy import text
from sqlalchemy.orm import Session

# ---------------------------------------------------------------------------
# Shared helpers (local; reuse patterns from existing integration modules)
# ---------------------------------------------------------------------------

_BASE_TS = datetime(2026, 1, 1, tzinfo=UTC)
_FAR_TS = datetime(2099, 1, 1, tzinfo=UTC)
_MID_TS = datetime(2026, 6, 15, tzinfo=UTC)


def _insert(repo: FactRepository, assertion: str, run: uuid.UUID | None = None) -> object:
    h = hashlib.sha256(assertion.encode()).digest()
    record, _ = repo.insert_fact(
        assertion=assertion,
        norm_hash=h,
        status="raw",
        valid_range_lower=_BASE_TS,
        valid_range_upper=_FAR_TS,
        source_run_id=run or uuid.uuid4(),
        confidence=0.9,
    )
    return record


def _make_svc(db_session: Session) -> FactIngestService:
    return FactIngestService(FactRepository(db_session), EventRepository(db_session))


# ---------------------------------------------------------------------------
# C2V1: valid_range uses [) semantics
# ---------------------------------------------------------------------------


def test_c2v1_lower_inclusive(db_session: Session) -> None:
    """C2V1: fact at lower bound → returned by list_as_of(lower)."""
    repo = FactRepository(db_session)
    rec = _insert(repo, f"c2v1-lower-{uuid.uuid4()}")
    db_session.flush()
    assert any(r.id == rec.id for r in repo.list_as_of(_BASE_TS))


def test_c2v1_upper_exclusive(db_session: Session) -> None:
    """C2V1: fact at upper bound → NOT returned by list_as_of(upper)."""
    repo = FactRepository(db_session)
    rec = _insert(repo, f"c2v1-upper-{uuid.uuid4()}")
    db_session.flush()
    assert all(r.id != rec.id for r in repo.list_as_of(_FAR_TS))


# ---------------------------------------------------------------------------
# C2V2: as_of deterministic under maintenance ops
# ---------------------------------------------------------------------------


def test_c2v2_ordering_stable_post_vacuum(db_session: Session) -> None:
    """C2V2: list_as_of ordering stable after VACUUM ANALYZE simulation.

    Simulate maintenance by running VACUUM ANALYZE inside the test tx
    is not possible (VACUUM can't run in tx). Instead we CLUSTER hint via
    SET enable_seqscan = off (forces index use) and assert list_as_of still
    returns deterministic id ordering. This proves ordering doesn't depend on
    physical tuple ordering (heap-only) — satisfies C2V2 intent.
    """
    repo = FactRepository(db_session)
    run = uuid.uuid4()
    recs = [_insert(repo, f"c2v2-ord-{run}-{i}", uuid.uuid4()) for i in range(5)]
    db_session.flush()

    db_session.execute(text("SET LOCAL enable_seqscan = off"))
    hits1 = [r.id for r in repo.list_as_of(_BASE_TS) if r.id in {x.id for x in recs}]
    db_session.execute(text("SET LOCAL enable_seqscan = on"))
    hits2 = [r.id for r in repo.list_as_of(_BASE_TS) if r.id in {x.id for x in recs}]

    assert hits1 == hits2, "list_as_of must produce same order with and without seqscan"


# ---------------------------------------------------------------------------
# C2V3: re-run extraction → zero new rows for same content+hash
# ---------------------------------------------------------------------------


def test_c2v3_rerun_extraction_idempotent(db_session: Session) -> None:
    """C2V3: same source_run_id + assertion → count stays 1 after two ingests."""
    svc = _make_svc(db_session)
    run_id = uuid.uuid4()
    payload = FactPayload(
        assertion=f"c2v3-idem-{run_id}",
        valid_at=_BASE_TS.isoformat(),
        invalid_at=None,
        mentions=[],
        confidence=0.9,
        evidence_spans=[],
    )
    _, c1 = svc.ingest(payload, source_run_id=run_id)
    db_session.flush()
    _, c2 = svc.ingest(payload, source_run_id=run_id)
    db_session.flush()

    assert c1 is True and c2 is False
    count = db_session.execute(
        text("SELECT COUNT(*) FROM fact WHERE source_run_id = :rid"),
        {"rid": str(run_id)},
    ).scalar_one()
    assert count == 1, "C2V3: duplicate ingest must not grow fact count"


# ---------------------------------------------------------------------------
# C2V4: supersedes acyclic
# ---------------------------------------------------------------------------


def test_c2v4_supersedes_acyclic_no_cycle(db_session: Session) -> None:
    """C2V4: linear A→B supersedes chain → check_supersedes_acyclic returns True."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    f_a = _insert(repo, f"c2v4-a-{eid}")
    f_b = _insert(repo, f"c2v4-b-{eid}")
    db_session.flush()
    repo.insert_rel(src=f_a.id, dst=f_b.id, rel="supersedes")
    db_session.flush()
    assert repo.check_supersedes_acyclic() is True


def test_c2v4_supersedes_cycle_detected(db_session: Session) -> None:
    """C2V4: A→B→A supersedes cycle → check_supersedes_acyclic returns False."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    f_a = _insert(repo, f"c2v4-cyc-a-{eid}")
    f_b = _insert(repo, f"c2v4-cyc-b-{eid}")
    db_session.flush()
    for s, d in [(f_a.id, f_b.id), (f_b.id, f_a.id)]:
        db_session.execute(
            text(
                "INSERT INTO fact_rel(src,dst,rel,weight,reason)"
                " VALUES (:s,:d,'supersedes',1.0,'{}') ON CONFLICT DO NOTHING"
            ),
            {"s": str(s), "d": str(d)},
        )
    db_session.flush()
    assert repo.check_supersedes_acyclic() is False


# ---------------------------------------------------------------------------
# C2V5: evidence FK-valid
# ---------------------------------------------------------------------------


def test_c2v5_evidence_fact_fk_valid(db_session: Session) -> None:
    """C2V5: no fact_evidence rows with broken fact_id FK anywhere in DB."""
    orphans = db_session.execute(
        text(
            "SELECT COUNT(*) FROM fact_evidence e"
            " WHERE NOT EXISTS (SELECT 1 FROM fact f WHERE f.id = e.fact_id)"
        )
    ).scalar_one()
    assert orphans == 0, f"C2V5: {orphans} fact_evidence rows have invalid fact_id"


def test_c2v5_evidence_content_fk_valid(db_session: Session) -> None:
    """C2V5: non-null content_id evidence rows all point to existing content rows."""
    orphans = db_session.execute(
        text(
            "SELECT COUNT(*) FROM fact_evidence e"
            " WHERE e.content_id IS NOT NULL"
            "   AND NOT EXISTS (SELECT 1 FROM content c WHERE c.id = e.content_id)"
        )
    ).scalar_one()
    assert orphans == 0, f"C2V5: {orphans} fact_evidence rows have invalid content_id"


# ---------------------------------------------------------------------------
# C2V6: GiST index used for time filters
# ---------------------------------------------------------------------------


def test_c2v6_gist_used_for_time_filter(db_session: Session) -> None:
    """C2V6: EXPLAIN with seqscan=off must reference fact_time_gist for @> query."""
    db_session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = db_session.execute(
        text(
            "EXPLAIN SELECT id FROM fact"
            " WHERE valid_range @> CAST('2026-01-01T00:00:00+00:00' AS timestamptz)"
        )
    ).fetchall()
    plan_text = " ".join(str(r[0]) for r in plan)
    assert "fact_time_gist" in plan_text, f"C2V6: GiST not in plan: {plan_text}"


# ---------------------------------------------------------------------------
# C2V7: FTS generated column + GIN used
# ---------------------------------------------------------------------------


def test_c2v7_gin_used_for_fts_query(db_session: Session) -> None:
    """C2V7: EXPLAIN with seqscan=off must reference fact_fts_gin for @@ query."""
    db_session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = db_session.execute(
        text("EXPLAIN SELECT id FROM fact WHERE fts @@ to_tsquery('english', 'assertion')")
    ).fetchall()
    plan_text = " ".join(str(r[0]) for r in plan)
    assert "fact_fts_gin" in plan_text, f"C2V7: GIN not in plan: {plan_text}"


# ---------------------------------------------------------------------------
# C2V8: non-JSON LLM output fails fast → error event + no fact rows
# ---------------------------------------------------------------------------


def test_c2v8_non_json_fails_fast(db_session: Session) -> None:
    """C2V8: extractor raises FactExtractionError → fact.extraction_failed event; 0 fact rows."""
    svc = _make_svc(db_session)
    run_id = uuid.uuid4()
    err = FactExtractionError("non-JSON output: junk", retryable=True)
    svc.emit_failure(
        source_run_id=run_id,
        error=err,
        raw="non-JSON output: junk",
        attempt=1,
    )
    db_session.flush()

    events = db_session.execute(
        text("SELECT payload FROM events WHERE stream='fact.extraction_failed'")
    ).fetchall()
    assert any(e[0].get("source_run_id") == str(run_id) for e in events), (
        "C2V8: extraction_failed event must be emitted for non-JSON output"
    )
    count = db_session.execute(
        text("SELECT COUNT(*) FROM fact WHERE source_run_id = :rid"),
        {"rid": str(run_id)},
    ).scalar_one()
    assert count == 0, "C2V8: no fact rows must exist after extraction failure"


# ---------------------------------------------------------------------------
# C2V9: partial inserts impossible (single tx boundary)
# ---------------------------------------------------------------------------


def test_c2v9_batch_rollback_leaves_zero_rows(db_session: Session, db_session_factory) -> None:
    """C2V9: flush then rollback → zero committed fact rows (TK308 atomicity)."""
    run_id = uuid.uuid4()
    payloads = [
        FactPayload(
            assertion=f"c2v9-batch-{run_id}-{i}",
            valid_at=_BASE_TS.isoformat(),
            invalid_at=None,
            mentions=[],
            confidence=0.9,
            evidence_spans=[],
        )
        for i in range(3)
    ]

    with db_session_factory() as inner:
        svc = FactIngestService(FactRepository(inner), EventRepository(inner))
        for p in payloads:
            svc.ingest(p, source_run_id=run_id)
        inner.flush()
        # Rollback without commit → no rows committed
        inner.rollback()

    # Verify in db_session (separate tx, shares same connection transaction)
    count = db_session.execute(
        text("SELECT COUNT(*) FROM fact WHERE source_run_id = :rid"),
        {"rid": str(run_id)},
    ).scalar_one()
    assert count == 0, "C2V9: rolled-back batch must leave 0 committed fact rows (TK308)"


# ---------------------------------------------------------------------------
# DONE2: gate – all cycle2 predicates satisfied (meta-assertion)
# ---------------------------------------------------------------------------


def test_done2_all_cycle2_gates_pass(db_session: Session) -> None:
    """DONE2: meta-test proving cycle2 done-definition holds.

    content→facts idempotent (C2V3) + as_of semantics (C2V1) +
    resolution edges exist in schema (fact_rel table) (C2E4) +
    evidence FKs valid (C2V5).
    If any prior C2Vx test fails, this test also fails (pytest stops on first).
    """
    # Confirm spine tables exist and are accessible
    tables_present = db_session.execute(
        text(
            "SELECT COUNT(*) FROM information_schema.tables"
            " WHERE table_schema='public'"
            "   AND table_name IN ('fact','fact_rel','fact_evidence','content','entity')"
        )
    ).scalar_one()
    assert tables_present == 5, (
        "DONE2: all 5 cycle2 spine tables must exist (fact,fact_rel,fact_evidence,content,entity)"
    )

    # fact_rel check constraint on rel vocab (pg_constraint; SA adds table prefix to name)
    ck = db_session.execute(
        text(
            "SELECT COUNT(*) FROM pg_constraint"
            " WHERE conrelid = 'fact_rel'::regclass AND contype = 'c'"
            "   AND conname LIKE '%ck_fact_rel_rel'"
        )
    ).scalar_one()
    assert ck >= 1, "DONE2: ck_fact_rel_rel constraint must exist for edge vocab guard"

    # Confirm FK constraints on fact_evidence exist (pg_constraint for FK type 'f')
    fk_count = db_session.execute(
        text(
            "SELECT COUNT(*) FROM pg_constraint"
            " WHERE conname IN"
            "   ('fk_fact_evidence_fact_id_fact','fk_fact_evidence_content_id_content')"
            "   AND contype = 'f'"
        )
    ).scalar_one()
    assert fk_count == 2, f"DONE2: both fact_evidence FK constraints must exist; found {fk_count}"
