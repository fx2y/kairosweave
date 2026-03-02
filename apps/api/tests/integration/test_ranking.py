"""Hybrid retrieval ranking invariant tests (N531/N532/ST324).

Covers:
  - Each axis standalone: lex, sem, fuz, struct return non-empty results.
  - Monotonic weight influence: increasing a channel's weight raises that channel's
    relative contribution (rank_corr_channel increases or stays equal).
  - Stable tie-break: deterministic sort order for equal-score facts (TK306).
  - find_hybrid: deterministic ranked output from combined channels.
  - N532: Planner assertions for GiST/GIN/HNSW indexes with enable_seqscan=off.

Reuse: db_session fixture + _insert helper pattern from test_fact_plane.py.
Snippet: ST324 monotonic + A0192 planner test pattern.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from kairosweave.domain.ranking import RankWeights
from kairosweave.infra.db.repositories.fact import FactRepository
from sqlalchemy import text
from sqlalchemy.orm import Session

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_RUN = uuid.uuid4()


def _make_fact(
    repo: FactRepository,
    assertion: str,
    lower: datetime,
    upper: datetime | None = None,
    run: UUID | None = None,
    confidence: float = 0.9,
    entity_ids: list[UUID] | None = None,
) -> Any:
    h = hashlib.sha256(assertion.encode()).digest()
    record, _ = repo.insert_fact(
        assertion=assertion,
        norm_hash=h,
        status="raw",
        valid_range_lower=lower,
        valid_range_upper=upper,
        source_run_id=run or _RUN,
        confidence=confidence,
        entity_ids=entity_ids,
    )
    return record


_BASE = datetime(2025, 1, 1, tzinfo=UTC)


def _ts(days: int = 0) -> datetime:
    return _BASE + timedelta(days=days)


# ---------------------------------------------------------------------------
# N522: Semantic channel standalone
# ---------------------------------------------------------------------------


def test_sem_channel_returns_closest_vector(db_session: Session) -> None:
    """Semantic channel ranks fact by cosine similarity (N522)."""
    repo = FactRepository(db_session)

    # Insert two facts; only the one with emb set will appear
    f_no_emb = _make_fact(repo, "alpha no emb", _ts(0))
    db_session.flush()

    # Insert a fact with an explicit embedding via raw SQL (emb must match vector(1536))
    q_emb = [0.1] * 1536
    doc_emb = [0.1] * 1536  # identical → distance ≈ 0, similarity ≈ 1
    doc_emb_far = [0.0] * 1536
    doc_emb_far[0] = 1.0  # orthogonal to q_emb

    def _set_emb(fact_id: UUID, emb: list[float]) -> None:
        emb_str = f"[{','.join(str(v) for v in emb)}]"
        db_session.execute(
            text(f"UPDATE fact SET emb = CAST('{emb_str}' AS vector) WHERE id = :fid"),
            {"fid": str(fact_id)},
        )

    f_near = _make_fact(repo, "near vector fact", _ts(0), run=uuid.uuid4())
    f_far = _make_fact(repo, "far vector fact", _ts(0), run=uuid.uuid4())
    db_session.flush()
    _set_emb(f_near.id, doc_emb)
    _set_emb(f_far.id, doc_emb_far)
    db_session.flush()

    results = repo.find_candidates_sem(q_emb, top_k=10)
    ids = [r[0] for r in results]
    scores = [r[1] for r in results]

    assert f_near.id in ids, "near fact must appear in semantic results"
    # f_no_emb has no embedding: must NOT appear
    assert f_no_emb.id not in ids
    # Scores must be descending (most similar first)
    assert scores == sorted(scores, reverse=True)
    # near vector must outscore far vector
    near_score = next(s for fid, s in results if fid == f_near.id)
    far_score = next(s for fid, s in results if fid == f_far.id)
    assert near_score > far_score


def test_hybrid_sem_channel_applies_ef_search(db_session: Session) -> None:
    """find_hybrid_hits must thread ef_search into SET LOCAL before sem retrieval."""
    repo = FactRepository(db_session)
    fact = _make_fact(repo, "semantic ef_search probe", _ts(0))
    emb = [0.2] * 1536
    db_session.flush()
    db_session.execute(
        text("UPDATE fact SET emb = CAST(:emb AS vector) WHERE id = :id"),
        {"emb": f"[{','.join(str(v) for v in emb)}]", "id": str(fact.id)},
    )
    db_session.flush()

    hits = repo.find_hybrid_hits(q_emb=emb, ef_search=123, top_k=5)
    ef_search = db_session.execute(text("SHOW hnsw.ef_search")).scalar_one()

    assert hits
    assert ef_search == "123"


# ---------------------------------------------------------------------------
# N523: Fuzzy channel standalone
# ---------------------------------------------------------------------------


def test_fuz_channel_returns_trigram_match(db_session: Session) -> None:
    """Fuzzy channel returns trigram-similar assertions (N523/ST316/TK313)."""
    repo = FactRepository(db_session)
    run = uuid.uuid4()
    f_match = _make_fact(repo, "Acme Corporation is growing", _ts(0), run=run)
    f_nomatch = _make_fact(repo, "completely unrelated zzz", _ts(0), run=run)
    db_session.flush()

    results = repo.find_candidates_fuz("Acme Corp", threshold=0.1, top_k=10)
    ids = [r[0] for r in results]
    scores = [r[1] for r in results]

    assert f_match.id in ids, "fuzzy match expected for similar text"
    assert f_nomatch.id not in ids, "dissimilar text must not match"
    assert scores == sorted(scores, reverse=True), "scores must be descending"


# ---------------------------------------------------------------------------
# N524: Struct channel standalone
# ---------------------------------------------------------------------------


def test_struct_channel_expands_via_fact_rel(db_session: Session) -> None:
    """Struct channel expands seeds via fact_rel edges (N524)."""
    repo = FactRepository(db_session)
    run = uuid.uuid4()

    seed = _make_fact(repo, "seed fact", _ts(0), run=run)
    neighbor = _make_fact(repo, "neighbor fact", _ts(0), run=uuid.uuid4())
    deep = _make_fact(repo, "deep neighbor", _ts(0), run=uuid.uuid4())
    unrelated = _make_fact(repo, "unrelated fact", _ts(0), run=uuid.uuid4())
    db_session.flush()

    # seed→neighbor (depth 1), neighbor→deep (depth 2)
    repo.insert_rel(seed.id, neighbor.id, "corroborates", weight=1.0)
    repo.insert_rel(neighbor.id, deep.id, "corroborates", weight=1.0)
    db_session.flush()

    results = repo.find_candidates_struct([seed.id], depth=2, top_k=10)
    ids = [r[0] for r in results]
    scores = [r[1] for r in results]

    assert neighbor.id in ids, "direct neighbor must be reachable at depth 1"
    assert deep.id in ids, "depth-2 neighbor must be reachable"
    assert seed.id not in ids, "seed must be excluded from output"
    assert unrelated.id not in ids, "unrelated fact must not appear"
    assert scores == sorted(scores, reverse=True), "scores must be descending"


def test_struct_channel_empty_seeds_returns_empty(db_session: Session) -> None:
    """Empty seed list returns empty result immediately (N524 guard)."""
    repo = FactRepository(db_session)
    assert repo.find_candidates_struct([]) == []


def test_struct_channel_depth1_only(db_session: Session) -> None:
    """depth=1 returns only direct neighbors, not depth-2 (N524)."""
    repo = FactRepository(db_session)
    run = uuid.uuid4()
    seed = _make_fact(repo, "depth1 seed", _ts(0), run=run)
    neighbor = _make_fact(repo, "depth1 neighbor", _ts(0), run=uuid.uuid4())
    deep = _make_fact(repo, "depth1 deep", _ts(0), run=uuid.uuid4())
    db_session.flush()
    repo.insert_rel(seed.id, neighbor.id, "corroborates", weight=1.0)
    repo.insert_rel(neighbor.id, deep.id, "corroborates", weight=1.0)
    db_session.flush()

    results = repo.find_candidates_struct([seed.id], depth=1, top_k=10)
    ids = [r[0] for r in results]
    assert neighbor.id in ids
    assert deep.id not in ids, "depth-2 node must not appear when depth=1"


# ---------------------------------------------------------------------------
# N525: Hybrid merge – basic smoke
# ---------------------------------------------------------------------------


def test_hybrid_returns_sorted_results(db_session: Session) -> None:
    """find_hybrid returns (id, score) list sorted score DESC (N525/TK306)."""
    repo = FactRepository(db_session)
    run = uuid.uuid4()
    # Insert facts with distinct assertions that FTS/trigram can differentiate
    _make_fact(repo, "quantum computing hardware trends", _ts(0), run=run)
    _make_fact(repo, "quantum physics research 2024", _ts(1), run=run)
    _make_fact(repo, "completely irrelevant text xyz", _ts(2), run=run)
    db_session.flush()

    results = repo.find_hybrid(q_text="quantum computing", top_k=10)
    assert isinstance(results, list)
    if results:
        scores = [s for _, s in results]
        assert scores == sorted(scores, reverse=True), "hybrid output must be score DESC"


def test_hybrid_empty_inputs_returns_empty(db_session: Session) -> None:
    """find_hybrid with no q_text and no q_emb returns empty list (N525)."""
    repo = FactRepository(db_session)
    result = repo.find_hybrid(q_text=None, q_emb=None)
    assert result == []


# ---------------------------------------------------------------------------
# N531: Monotonic ranking tests (ST324)
# ---------------------------------------------------------------------------


def _run_lex_query(
    repo: FactRepository, q: str, weights: RankWeights, top_k: int = 20
) -> list[tuple[UUID, float]]:
    """Run hybrid query and return results."""
    return repo.find_hybrid(q_text=q, weights=weights, top_k=top_k)


def _lex_rank_corr(results: list[tuple[UUID, float]], lex_scores: dict[UUID, float]) -> float:
    """Compute mean lex score of top results (proxy for lex channel influence)."""
    if not results:
        return 0.0
    top_ids = [fid for fid, _ in results[:5]]
    return sum(lex_scores.get(fid, 0.0) for fid in top_ids) / max(len(top_ids), 1)


def test_monotonic_higher_lex_weight_increases_lex_influence(db_session: Session) -> None:
    """Increasing w_lex must not decrease lex channel's influence on top results (N531/ST324)."""
    repo = FactRepository(db_session)
    run = uuid.uuid4()
    # Insert facts with varying FTS relevance to "machine learning"
    _make_fact(repo, "machine learning algorithms are efficient", _ts(0), run=run)
    _make_fact(repo, "machine learning model training", _ts(1), run=run)
    _make_fact(repo, "deep learning neural networks", _ts(2), run=run)
    _make_fact(repo, "unrelated topic about cooking", _ts(3), run=run)
    db_session.flush()

    q = "machine learning"
    # Fetch raw lex scores to use as ground truth
    lex_scores = dict(repo.find_candidates_lex(q, top_k=20))

    weights_a = RankWeights(w_lex=0.10, w_sem=0.60, w_time=0.20, w_struct=0.10)
    weights_b = RankWeights(w_lex=0.70, w_sem=0.10, w_time=0.10, w_struct=0.10)

    assert weights_b.w_lex > weights_a.w_lex, "test precondition: b has higher lex weight"

    results_a = _run_lex_query(repo, q, weights_a)
    results_b = _run_lex_query(repo, q, weights_b)

    corr_a = _lex_rank_corr(results_a, lex_scores)
    corr_b = _lex_rank_corr(results_b, lex_scores)

    # Higher lex weight must not reduce lex influence (monotonic non-decrease)
    assert corr_b >= corr_a, (
        f"Increasing w_lex must not decrease lex influence: corr_a={corr_a}, corr_b={corr_b}"
    )


def test_monotonic_higher_struct_weight_expands_struct_candidates(db_session: Session) -> None:
    """Increasing w_struct must not reduce struct-reachable facts in top results (N531)."""
    repo = FactRepository(db_session)
    run = uuid.uuid4()
    seed = _make_fact(repo, "seed node for struct test anchor", _ts(0), run=run)
    neighbor = _make_fact(repo, "struct neighbor candidate fact", _ts(1), run=uuid.uuid4())
    _make_fact(repo, "seed node anchor text query", _ts(2), run=uuid.uuid4())
    db_session.flush()
    repo.insert_rel(seed.id, neighbor.id, "corroborates", weight=1.0)
    db_session.flush()

    q = "seed node anchor text query"
    w_low_struct = RankWeights(w_lex=0.60, w_sem=0.20, w_time=0.10, w_struct=0.10)
    w_high_struct = RankWeights(w_lex=0.30, w_sem=0.20, w_time=0.10, w_struct=0.40)

    assert w_high_struct.w_struct > w_low_struct.w_struct

    res_low = repo.find_hybrid(q_text=q, weights=w_low_struct, seed_ids=[seed.id], top_k=10)
    res_high = repo.find_hybrid(q_text=q, weights=w_high_struct, seed_ids=[seed.id], top_k=10)

    ids_low = {fid for fid, _ in res_low}
    ids_high = {fid for fid, _ in res_high}

    # Struct-reachable neighbor's score (rank position) must not worsen with higher w_struct
    struct_ids_low = {fid for fid in ids_low if fid == neighbor.id}

    # If neighbor was already in top results with low struct weight, high weight must keep it
    if struct_ids_low:
        assert neighbor.id in ids_high, (
            "struct-reachable neighbor must stay in top results when w_struct increases"
        )


def test_stable_tie_break_is_deterministic(db_session: Session) -> None:
    """Equal-score facts must sort by upper(valid_range) DESC then id ASC (N531/TK306)."""
    repo = FactRepository(db_session)
    run = uuid.uuid4()
    # Insert facts with identical assertions (same lex/fuz score) but different timestamps
    f_early = _make_fact(repo, "identical assertion for tie break", _ts(0), upper=_ts(5), run=run)
    f_late = _make_fact(
        repo, "identical assertion for tie break", _ts(0), upper=_ts(10), run=uuid.uuid4()
    )
    db_session.flush()

    results = repo.find_hybrid(q_text="identical assertion tie break", top_k=10)
    ids = [fid for fid, _ in results]

    if f_early.id in ids and f_late.id in ids:
        idx_early = ids.index(f_early.id)
        idx_late = ids.index(f_late.id)
        # f_late has upper=_ts(10) > _ts(5); with equal scores, later upper sorts first
        assert idx_late <= idx_early, (
            "fact with later upper bound must appear first when scores are tied (TK306)"
        )


# ---------------------------------------------------------------------------
# N532: Planner index assertions (C3V2) – GiST/GIN/HNSW (A0192 pattern)
# TK312: seqscan must be off to get signal on small tables in CI.
# ---------------------------------------------------------------------------


def test_time_gist_index_in_explain(db_session: Session) -> None:
    """EXPLAIN for valid_range @> query must reference fact_time_gist (N532/C3V2)."""
    db_session.execute(text("SET enable_seqscan = off"))
    plan = db_session.execute(
        text("EXPLAIN SELECT id FROM fact WHERE valid_range @> CAST(:ts AS timestamptz)"),
        {"ts": "2025-01-01T00:00:00+00:00"},
    ).fetchall()
    plan_text = " ".join(str(r[0]) for r in plan)
    assert "fact_time_gist" in plan_text, f"GiST index not used: {plan_text}"


def test_fts_gin_index_in_explain(db_session: Session) -> None:
    """EXPLAIN for fts @@ query must reference fact_fts_gin (N532/C3V2)."""
    db_session.execute(text("SET enable_seqscan = off"))
    plan = db_session.execute(
        text("EXPLAIN SELECT id FROM fact WHERE fts @@ websearch_to_tsquery('english', :q)"),
        {"q": "machine learning"},
    ).fetchall()
    plan_text = " ".join(str(r[0]) for r in plan)
    assert "fact_fts_gin" in plan_text, f"GIN index not used: {plan_text}"


def test_hnsw_index_in_explain(db_session: Session) -> None:
    """EXPLAIN for emb <=> ORDER BY must reference fact_emb_hnsw (N532/C3V2).

    HNSW index requires a non-trivial row count; the partial index (WHERE emb IS NOT NULL)
    means seqscan=off alone may not force HNSW on tiny tables. We insert a row with a real
    embedding vector so the planner sees the partial index as non-empty.
    """
    import json as _json

    repo = FactRepository(db_session)
    emb = [0.1] * 1536
    h = hashlib.sha256(b"hnsw_explain_probe").digest()
    record, _ = repo.insert_fact(
        assertion="hnsw explain probe",
        norm_hash=h,
        status="raw",
        valid_range_lower=_ts(0),
        valid_range_upper=None,
        source_run_id=uuid.uuid4(),
    )
    db_session.execute(
        text("UPDATE fact SET emb = CAST(:emb AS vector) WHERE id = :id"),
        {"emb": _json.dumps(emb), "id": str(record.id)},
    )
    db_session.flush()

    db_session.execute(text("SET enable_seqscan = off"))
    plan = db_session.execute(
        text(
            "EXPLAIN SELECT id, emb <=> CAST(:emb AS vector) AS dist"
            " FROM fact"
            " WHERE emb IS NOT NULL"
            " ORDER BY dist"
            " LIMIT 10"
        ),
        {"emb": _json.dumps(emb)},
    ).fetchall()
    plan_text = " ".join(str(r[0]) for r in plan)
    assert "fact_emb_hnsw" in plan_text, f"HNSW index not used: {plan_text}"
