"""Resolution integration tests: N411 candidates, N412 judge edges, N413 status,
N421 synthesis, N422 acyclic.

N411: entity_ids+valid_range overlap recall; bounded 200; trigram/semantic gating.
N412: judge edge ingest idempotent; rel allowlist enforced; event receipt emitted.
N413: derived status precedence: superseded > contradicted > corroborated > stored.
N421: synthesized fact + derived_from lineage; parent rows never mutated.
N422: supersedes acyclic check; cycle introduced → returns False.

Reuse patterns:
  - db_session from conftest (D6/A0148)
  - _insert helper mirrors test_fact_plane.py (A0148)
  - emit event-check style from test_fact_ingest.py
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from uuid import UUID

import pytest  # noqa: F401
from kairosweave.domain.resolution import (
    JudgeEdgeError,
    JudgeEdgePayload,
    validate_judge_edge,
)
from kairosweave.infra.db import EventRepository, FactRepository
from kairosweave.services.resolution import ResolutionService
from sqlalchemy import text
from sqlalchemy.orm import Session

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_BASE_TS = datetime(2026, 1, 1, tzinfo=UTC)
_FAR_TS = datetime(2099, 1, 1, tzinfo=UTC)


def _insert(
    repo: FactRepository,
    assertion: str,
    lower: datetime = _BASE_TS,
    upper: datetime | None = _FAR_TS,
    entity_ids: list[UUID] | None = None,
    run: UUID | None = None,
) -> object:
    """Insert a raw fact; mirrors test_fact_plane._insert helper."""
    h = hashlib.sha256(assertion.encode()).digest()
    record, _ = repo.insert_fact(
        assertion=assertion,
        norm_hash=h,
        status="raw",
        valid_range_lower=lower,
        valid_range_upper=upper,
        source_run_id=run or uuid.uuid4(),
        confidence=0.9,
        entity_ids=entity_ids,
    )
    return record


def _make_svc(db_session: Session) -> ResolutionService:
    return ResolutionService(
        fact_repo=FactRepository(db_session),
        event_repo=EventRepository(db_session),
    )


# ---------------------------------------------------------------------------
# N411: Candidate generation
# ---------------------------------------------------------------------------


def test_candidates_entity_overlap_returns_hits(db_session: Session) -> None:
    """N411/N4111: shared entity_id + overlapping valid_range → in candidate pool."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    run1, run2 = uuid.uuid4(), uuid.uuid4()
    f1 = _insert(repo, f"candidate-src-{run1}", entity_ids=[eid], run=run1)
    f2 = _insert(repo, f"candidate-dst-{run2}", entity_ids=[eid], run=run2)
    db_session.flush()

    candidates = repo.find_candidates(f1.id)
    assert f2.id in candidates, "shared entity_id + overlapping range must be in candidate pool"


def test_candidates_no_entity_overlap_excluded(db_session: Session) -> None:
    """N411/N4111: disjoint entity_ids → not in candidate pool."""
    repo = FactRepository(db_session)
    run1, run2 = uuid.uuid4(), uuid.uuid4()
    f1 = _insert(repo, f"no-overlap-src-{run1}", entity_ids=[uuid.uuid4()], run=run1)
    f2 = _insert(repo, f"no-overlap-dst-{run2}", entity_ids=[uuid.uuid4()], run=run2)
    db_session.flush()

    candidates = repo.find_candidates(f1.id)
    assert f2.id not in candidates, "disjoint entity_ids must not appear in candidate pool"


def test_candidates_bounded_limit(db_session: Session) -> None:
    """N411/TK307: candidate count never exceeds requested limit."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    run_base = uuid.uuid4()
    ref = _insert(repo, f"bounded-ref-{run_base}", entity_ids=[eid], run=run_base)
    for i in range(10):
        _insert(repo, f"bounded-item-{run_base}-{i}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    candidates = repo.find_candidates(ref.id, limit=5)
    assert len(candidates) <= 5, "find_candidates must respect limit cap (TK307)"


def test_candidates_self_excluded(db_session: Session) -> None:
    """N411: reference fact itself must never appear in its own candidate pool."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    run = uuid.uuid4()
    f1 = _insert(repo, f"self-excl-{run}", entity_ids=[eid], run=run)
    db_session.flush()

    candidates = repo.find_candidates(f1.id)
    assert f1.id not in candidates, "fact must not appear as its own candidate"


def test_candidates_no_overlap_empty_entity_ids(db_session: Session) -> None:
    """N411/N4111: facts with empty entity_ids [] && [] = false → excluded."""
    repo = FactRepository(db_session)
    run1, run2 = uuid.uuid4(), uuid.uuid4()
    f1 = _insert(repo, f"empty-eid-src-{run1}", entity_ids=[], run=run1)
    f2 = _insert(repo, f"empty-eid-dst-{run2}", entity_ids=[], run=run2)
    db_session.flush()

    # Empty arrays: {} && {} = false in PG; no candidates expected
    candidates = repo.find_candidates(f1.id)
    assert f2.id not in candidates, "empty entity_ids facts must not overlap-match each other"


# ---------------------------------------------------------------------------
# N412: Judge edge ingestion
# ---------------------------------------------------------------------------


def test_validate_judge_edge_valid(db_session: Session) -> None:
    """N412/N4121: valid judge JSON → JudgeEdgePayload with correct fields."""
    src, dst = uuid.uuid4(), uuid.uuid4()
    raw = json.dumps(
        {
            "src": str(src),
            "dst": str(dst),
            "rel": "supersedes",
            "confidence": 0.85,
            "reason": {"why": "newer data", "signals": ["date_later", "source_authoritative"]},
        }
    )
    payload = validate_judge_edge(raw)
    assert payload.src == src
    assert payload.dst == dst
    assert payload.rel == "supersedes"
    assert abs(payload.confidence - 0.85) < 1e-9
    assert payload.reason["why"] == "newer data"


def test_validate_judge_edge_allowlist_enforced() -> None:
    """N412/N4121: rel outside allowlist → JudgeEdgeError."""
    raw = json.dumps(
        {
            "src": str(uuid.uuid4()),
            "dst": str(uuid.uuid4()),
            "rel": "derived_from",  # internal-only; not in JUDGE_REL_ALLOWLIST
            "confidence": 0.5,
            "reason": {"why": "test", "signals": []},
        }
    )
    with pytest.raises(JudgeEdgeError, match="allowlist"):
        validate_judge_edge(raw)


def test_validate_judge_edge_missing_field() -> None:
    """N412/N4121: missing required field → JudgeEdgeError."""
    raw = json.dumps({"src": str(uuid.uuid4()), "rel": "supersedes", "confidence": 0.5})
    with pytest.raises(JudgeEdgeError, match="missing required field"):
        validate_judge_edge(raw)


def test_validate_judge_edge_missing_reason_why() -> None:
    """N412/N4121: reason without 'why' → JudgeEdgeError."""
    raw = json.dumps(
        {
            "src": str(uuid.uuid4()),
            "dst": str(uuid.uuid4()),
            "rel": "corroborates",
            "confidence": 0.7,
            "reason": {"signals": ["ok"]},  # missing 'why'
        }
    )
    with pytest.raises(JudgeEdgeError, match="reason.why"):
        validate_judge_edge(raw)


def test_validate_judge_edge_non_json() -> None:
    """N412: non-JSON input → JudgeEdgeError."""
    with pytest.raises(JudgeEdgeError, match="non-JSON"):
        validate_judge_edge("not valid json {{")


def test_judge_edge_ingest_idempotent(db_session: Session) -> None:
    """N412/N4122: duplicate judge edge → ON CONFLICT DO NOTHING; single row."""
    repo = FactRepository(db_session)
    svc = _make_svc(db_session)
    eid = uuid.uuid4()

    f1 = _insert(repo, f"judge-src-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f2 = _insert(repo, f"judge-dst-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    payload = JudgeEdgePayload(
        src=f1.id,
        dst=f2.id,
        rel="supersedes",
        confidence=0.9,
        reason={"why": "newer", "signals": ["date"]},
    )
    svc.ingest_judge_edge(payload)
    db_session.flush()
    svc.ingest_judge_edge(payload)  # duplicate → DO NOTHING
    db_session.flush()

    count = db_session.execute(
        text("SELECT COUNT(*) FROM fact_rel WHERE src=:s AND dst=:d AND rel='supersedes'"),
        {"s": str(f1.id), "d": str(f2.id)},
    ).scalar_one()
    assert count == 1, "duplicate judge edge must be idempotent (ON CONFLICT DO NOTHING)"


def test_judge_edge_ingest_emits_event(db_session: Session) -> None:
    """N412: ingest_judge_edge emits fact.edge_judged event receipt."""
    repo = FactRepository(db_session)
    svc = _make_svc(db_session)
    eid = uuid.uuid4()

    f1 = _insert(repo, f"evt-src-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f2 = _insert(repo, f"evt-dst-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    payload = JudgeEdgePayload(
        src=f1.id,
        dst=f2.id,
        rel="corroborates",
        confidence=0.75,
        reason={"why": "consistent", "signals": ["source_match"]},
    )
    svc.ingest_judge_edge(payload)
    db_session.flush()

    events = db_session.execute(
        text("SELECT payload FROM events WHERE stream='fact.edge_judged'")
    ).fetchall()
    assert len(events) >= 1
    found = any(e[0].get("src") == str(f1.id) for e in events)
    assert found, "fact.edge_judged event must carry src fact_id"


# ---------------------------------------------------------------------------
# N413: Derived status projection
# ---------------------------------------------------------------------------


def test_derived_status_raw_when_no_edges(db_session: Session) -> None:
    """N413: fact with no incoming edges → derived status = stored status (raw)."""
    repo = FactRepository(db_session)
    f = _insert(repo, f"status-raw-{uuid.uuid4()}", run=uuid.uuid4())
    db_session.flush()

    status = repo.get_derived_status(f.id)
    assert status == "raw", "no incoming edges → derived status falls back to stored status"


def test_derived_status_superseded_wins(db_session: Session) -> None:
    """N413/N4131: supersedes edge → dst derived status = superseded (highest precedence)."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    f_new = _insert(repo, f"sup-new-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f_old = _insert(repo, f"sup-old-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    repo.insert_rel(src=f_new.id, dst=f_old.id, rel="supersedes")
    db_session.flush()

    status = repo.get_derived_status(f_old.id)
    assert status == "superseded", "incoming supersedes edge → derived status must be 'superseded'"


def test_derived_status_contradicted(db_session: Session) -> None:
    """N413/N4131: contradicts edge → dst derived status = contradicted."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    f_a = _insert(repo, f"contra-a-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f_b = _insert(repo, f"contra-b-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    repo.insert_rel(src=f_a.id, dst=f_b.id, rel="contradicts")
    db_session.flush()

    status = repo.get_derived_status(f_b.id)
    assert status == "contradicted"


def test_derived_status_corroborated(db_session: Session) -> None:
    """N413/N4131: corroborates edge → dst derived status = corroborated."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    f_a = _insert(repo, f"corrob-a-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f_b = _insert(repo, f"corrob-b-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    repo.insert_rel(src=f_a.id, dst=f_b.id, rel="corroborates")
    db_session.flush()

    status = repo.get_derived_status(f_b.id)
    assert status == "corroborated"


def test_derived_status_superseded_wins_over_corroborated(db_session: Session) -> None:
    """N413/N4131: both supersedes + corroborates incoming → superseded wins (highest)."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    f_src1 = _insert(repo, f"prec-sup-{eid}-1", entity_ids=[eid], run=uuid.uuid4())
    f_src2 = _insert(repo, f"prec-cor-{eid}-2", entity_ids=[eid], run=uuid.uuid4())
    f_dst = _insert(repo, f"prec-dst-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    repo.insert_rel(src=f_src1.id, dst=f_dst.id, rel="supersedes")
    repo.insert_rel(src=f_src2.id, dst=f_dst.id, rel="corroborates")
    db_session.flush()

    status = repo.get_derived_status(f_dst.id)
    assert status == "superseded", "supersedes must win over corroborates in precedence"


# ---------------------------------------------------------------------------
# N421: Synthesis fact rows
# ---------------------------------------------------------------------------


def test_synthesize_creates_fact_with_status_synthesized(db_session: Session) -> None:
    """N421: synthesize() creates fact with status=synthesized."""
    repo = FactRepository(db_session)
    svc = _make_svc(db_session)
    eid = uuid.uuid4()

    f_a = _insert(repo, f"synth-parent-a-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f_b = _insert(repo, f"synth-parent-b-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    run = uuid.uuid4()
    synth, created = svc.synthesize(
        assertion=f"synthesized-from-{eid}",
        parent_ids=[f_a.id, f_b.id],
        source_run_id=run,
        valid_range_lower=_BASE_TS,
    )
    db_session.flush()

    assert created is True
    row = db_session.execute(
        text("SELECT status::text FROM fact WHERE id=:id"), {"id": str(synth.id)}
    ).scalar_one()
    assert row == "synthesized", "synthesized fact must have status=synthesized"


def test_synthesize_creates_derived_from_edges(db_session: Session) -> None:
    """N421/N4211: synthesize() inserts derived_from edges for all parent_ids."""
    repo = FactRepository(db_session)
    svc = _make_svc(db_session)
    eid = uuid.uuid4()

    f_a = _insert(repo, f"lineage-a-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f_b = _insert(repo, f"lineage-b-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    run = uuid.uuid4()
    synth, _ = svc.synthesize(
        assertion=f"lineage-synth-{eid}",
        parent_ids=[f_a.id, f_b.id],
        source_run_id=run,
        valid_range_lower=_BASE_TS,
    )
    db_session.flush()

    edges = db_session.execute(
        text("SELECT dst FROM fact_rel WHERE src=:sid AND rel='derived_from'"),
        {"sid": str(synth.id)},
    ).fetchall()
    dst_ids = {UUID(str(r[0])) for r in edges}
    assert f_a.id in dst_ids, "derived_from edge to parent A must exist"
    assert f_b.id in dst_ids, "derived_from edge to parent B must exist"


def test_synthesize_parent_rows_not_mutated(db_session: Session) -> None:
    """N421/TK302: synthesize() never updates parent fact status (append-only)."""
    repo = FactRepository(db_session)
    svc = _make_svc(db_session)
    eid = uuid.uuid4()

    parent = _insert(repo, f"immutable-parent-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    svc.synthesize(
        assertion=f"immutable-synth-{eid}",
        parent_ids=[parent.id],
        source_run_id=uuid.uuid4(),
        valid_range_lower=_BASE_TS,
    )
    db_session.flush()

    status_after = db_session.execute(
        text("SELECT status::text FROM fact WHERE id=:id"), {"id": str(parent.id)}
    ).scalar_one()
    assert status_after == "raw", "synthesize() must never mutate parent fact status (TK302)"


def test_synthesize_idempotent(db_session: Session) -> None:
    """N421: same source_run_id + assertion → second synthesize returns created=False."""
    repo = FactRepository(db_session)
    svc = _make_svc(db_session)
    eid = uuid.uuid4()
    parent = _insert(repo, f"idem-parent-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    run = uuid.uuid4()
    kwargs = {
        "assertion": f"idem-synth-{eid}",
        "parent_ids": [parent.id],
        "source_run_id": run,
        "valid_range_lower": _BASE_TS,
    }
    _, c1 = svc.synthesize(**kwargs)
    db_session.flush()
    _, c2 = svc.synthesize(**kwargs)
    db_session.flush()

    assert c1 is True and c2 is False, "synthesize is idempotent on same run_id+assertion"


def test_synthesize_emits_event(db_session: Session) -> None:
    """N421: synthesize() emits fact.synthesized receipt on creation."""
    repo = FactRepository(db_session)
    svc = _make_svc(db_session)
    eid = uuid.uuid4()
    parent = _insert(repo, f"evt-synth-parent-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    run = uuid.uuid4()
    synth, _ = svc.synthesize(
        assertion=f"evt-synth-{eid}",
        parent_ids=[parent.id],
        source_run_id=run,
        valid_range_lower=_BASE_TS,
    )
    db_session.flush()

    events = db_session.execute(
        text("SELECT payload FROM events WHERE stream='fact.synthesized'")
    ).fetchall()
    assert any(e[0].get("fact_id") == str(synth.id) for e in events), (
        "fact.synthesized event must carry synthesized fact_id"
    )


# ---------------------------------------------------------------------------
# N422: Acyclic supersession invariant
# ---------------------------------------------------------------------------


def test_acyclic_when_no_supersedes_edges(db_session: Session) -> None:
    """N422: no supersedes edges in DB → check_supersedes_acyclic returns True."""
    repo = FactRepository(db_session)
    assert repo.check_supersedes_acyclic() is True, "empty supersedes graph must be acyclic"


def test_acyclic_with_valid_chain(db_session: Session) -> None:
    """N422: A supersedes B (no cycle) → check_supersedes_acyclic returns True."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    f_a = _insert(repo, f"chain-a-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f_b = _insert(repo, f"chain-b-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    repo.insert_rel(src=f_a.id, dst=f_b.id, rel="supersedes")
    db_session.flush()

    assert repo.check_supersedes_acyclic() is True, "A→B chain without cycle must be acyclic"


def test_acyclic_detects_direct_cycle(db_session: Session) -> None:
    """N422/ST312: A supersedes B; B supersedes A → cycle detected → returns False."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    f_a = _insert(repo, f"cycle-a-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f_b = _insert(repo, f"cycle-b-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    # Bypass ON CONFLICT DO NOTHING by using distinct rel edges; instead force a real cycle
    # by inserting A→B then B→A using raw SQL (bypassing ck constraint mismatch)
    db_session.execute(
        text(
            "INSERT INTO fact_rel(src, dst, rel, weight, reason)"
            " VALUES (:s, :d, 'supersedes', 1.0, '{}') ON CONFLICT DO NOTHING"
        ),
        {"s": str(f_a.id), "d": str(f_b.id)},
    )
    db_session.execute(
        text(
            "INSERT INTO fact_rel(src, dst, rel, weight, reason)"
            " VALUES (:s, :d, 'supersedes', 1.0, '{}') ON CONFLICT DO NOTHING"
        ),
        {"s": str(f_b.id), "d": str(f_a.id)},
    )
    db_session.flush()

    assert repo.check_supersedes_acyclic() is False, (
        "A→B→A supersedes cycle must be detected (N422/ST312)"
    )


def test_acyclic_detects_indirect_cycle(db_session: Session) -> None:
    """N422/ST312: A→B→C→A cycle → detected → returns False."""
    repo = FactRepository(db_session)
    eid = uuid.uuid4()
    f_a = _insert(repo, f"tri-a-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f_b = _insert(repo, f"tri-b-{eid}", entity_ids=[eid], run=uuid.uuid4())
    f_c = _insert(repo, f"tri-c-{eid}", entity_ids=[eid], run=uuid.uuid4())
    db_session.flush()

    for s, d in [(f_a.id, f_b.id), (f_b.id, f_c.id), (f_c.id, f_a.id)]:
        db_session.execute(
            text(
                "INSERT INTO fact_rel(src, dst, rel, weight, reason)"
                " VALUES (:s, :d, 'supersedes', 1.0, '{}') ON CONFLICT DO NOTHING"
            ),
            {"s": str(s), "d": str(d)},
        )
    db_session.flush()

    assert repo.check_supersedes_acyclic() is False, (
        "A→B→C→A indirect cycle must be detected (N422/ST312)"
    )
