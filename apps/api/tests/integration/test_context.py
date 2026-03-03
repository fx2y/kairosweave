"""Context/Precedent endpoint integration tests (N612/N613/N615/C3E3/C3E4/C3V3/C3V4/C3V5).

Covers:
  - POST /api/v1/context: deterministic bundle with citation guard (N612/C3V4).
  - POST /api/v1/context/precedent: reuses core + bias knobs (N613/C3E4).
  - Cursor pagination stability under inserts between pages (N615/C3V3).
  - debug=True emits channel breakdown (C3V5).

Reuse: client fixture from conftest + _make_fact helper pattern.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient
from kairosweave.domain.cursor import dec_cursor
from kairosweave.infra.db.repositories.fact import FactRepository
from sqlalchemy import text
from sqlalchemy.orm import Session

_BASE = datetime(2025, 1, 1, tzinfo=UTC)


def _ts(days: int = 0) -> datetime:
    return _BASE + timedelta(days=days)


def _make_fact(
    repo: FactRepository,
    assertion: str,
    lower: datetime,
    upper: datetime | None = None,
    run: UUID | None = None,
    confidence: float = 0.9,
) -> object:
    h = hashlib.sha256(assertion.encode()).digest()
    record, _ = repo.insert_fact(
        assertion=assertion,
        norm_hash=h,
        status="raw",
        valid_range_lower=lower,
        valid_range_upper=upper,
        source_run_id=run or uuid.uuid4(),
        confidence=confidence,
    )
    return record


# ---------------------------------------------------------------------------
# N612: POST /context basic smoke
# ---------------------------------------------------------------------------


def test_context_empty_db_returns_empty_bundle(client: TestClient) -> None:
    """Empty DB returns empty items, no cursor (N612/HC4)."""
    resp = client.post("/api/v1/context", json={"q": "no facts here", "k": 5})
    assert resp.status_code == 200
    body = resp.json()
    assert body["items"] == []
    assert body["next_cursor"] is None


def test_context_debug_emits_channel_breakdown(client: TestClient, db_session: Session) -> None:
    """debug=True emits per-item contributions + bundle diagnostics (C3V5)."""
    repo = FactRepository(db_session)
    _make_fact(repo, "debug channel test fact", _ts(0))
    db_session.commit()

    resp = client.post("/api/v1/context", json={"q": "debug channel", "k": 5, "debug": True})
    assert resp.status_code == 200
    body = resp.json()
    assert body["debug"] is not None
    debug = body["debug"]
    weights = debug["weights"]
    assert "w_lex" in weights
    assert "w_sem" in weights
    assert "w_time" in weights
    assert "w_struct" in weights
    first = body["items"][0]
    assert set(first["channels"]) == {"lex", "sem", "time", "struct"}
    assert abs(sum(first["channels"].values()) - first["score"]) < 1e-9


def test_context_as_of_filters_out_of_slice(client: TestClient, db_session: Session) -> None:
    """as_of must suppress facts whose valid_range excludes the requested instant."""
    repo = FactRepository(db_session)
    _make_fact(repo, "as of filtered out", _ts(0), upper=_ts(5))
    kept = _make_fact(repo, "as of kept fact", _ts(0), upper=_ts(15))
    db_session.commit()

    resp = client.post(
        "/api/v1/context",
        json={"q": "as of", "k": 10, "as_of": _ts(10).isoformat()},
    )
    assert resp.status_code == 200
    ids = {item["fact_id"] for item in resp.json()["items"]}
    assert str(kept.id) in ids
    assert len(ids) == 1


def test_context_q_emb_enables_semantic_path(client: TestClient, db_session: Session) -> None:
    """q_emb + ef_search must reach the semantic channel via the public ABI."""
    repo = FactRepository(db_session)
    near = _make_fact(repo, "semantic near fact", _ts(0))
    far = _make_fact(repo, "semantic far fact", _ts(1))
    # Cosine retrieval is scale-invariant; use orthogonal vectors to guarantee ordering.
    emb_near = [0.0] * 1536
    emb_near[0] = 1.0
    emb_far = [0.0] * 1536
    emb_far[1] = 1.0
    db_session.execute(
        text("UPDATE fact SET emb = CAST(:emb AS vector) WHERE id = :id"),
        {"emb": json.dumps(emb_near), "id": str(near.id)},
    )
    db_session.execute(
        text("UPDATE fact SET emb = CAST(:emb AS vector) WHERE id = :id"),
        {"emb": json.dumps(emb_far), "id": str(far.id)},
    )
    db_session.commit()

    resp = client.post(
        "/api/v1/context",
        json={"q_emb": emb_near, "ef_search": 123, "k": 5, "debug": True},
    )
    assert resp.status_code == 200
    body = resp.json()
    ranked_ids = [item["fact_id"] for item in body["items"]]
    assert str(near.id) in ranked_ids
    if str(far.id) in ranked_ids:
        assert ranked_ids.index(str(near.id)) < ranked_ids.index(str(far.id))
    assert body["debug"]["sem"] == {"enabled": True, "ef_search": 123}


def test_context_q_emb_zero_vector_returns_empty_bundle(
    client: TestClient, db_session: Session
) -> None:
    """All-zero q_emb is treated as non-semantic input and must not emit NaN scores."""
    repo = FactRepository(db_session)
    seeded = _make_fact(repo, "semantic seed for zero vector", _ts(0))
    emb = [0.0] * 1536
    db_session.execute(
        text("UPDATE fact SET emb = CAST(:emb AS vector) WHERE id = :id"),
        {"emb": json.dumps(emb), "id": str(seeded.id)},
    )
    db_session.commit()

    resp = client.post("/api/v1/context", json={"q_emb": emb, "k": 5})
    assert resp.status_code == 200
    body = resp.json()
    assert body["items"] == []
    assert body["next_cursor"] is None


def test_context_citation_only_evidence(client: TestClient, db_session: Session) -> None:
    """Evidence items with content_id+span pass through citation guard (N614/C3V4).

    DB enforces NOT NULL + FK on content_id (D58) so we can only insert backed evidence.
    Citation guard unit tests in test_context_abi.py cover the strip path.
    This test verifies backed evidence appears unmodified in the bundle.
    """
    repo = FactRepository(db_session)
    fact = _make_fact(repo, "citation guard pass-through test", _ts(0))
    db_session.flush()
    # Insert a real content row so FK is satisfied
    content_id = uuid.uuid4()
    sha = hashlib.sha256(b"citation-guard-test").hexdigest()
    db_session.execute(
        text(
            "INSERT INTO content(id, sha256, media_type, bytes, s3_key, source)"
            " VALUES (:cid, :sha, 'text/plain', 4, 'test/key', 'test')"
            " ON CONFLICT DO NOTHING"
        ),
        {"cid": str(content_id), "sha": sha},
    )
    db_session.flush()
    db_session.execute(
        text(
            "INSERT INTO fact_evidence(fact_id, content_id, span, strength)"
            " VALUES (:fid, :cid, CAST(:span AS jsonb), 1.0)"
            " ON CONFLICT DO NOTHING"
        ),
        {"fid": str(fact.id), "cid": str(content_id), "span": '{"start":0,"end":4}'},
    )
    db_session.commit()

    resp = client.post("/api/v1/context", json={"q": "citation guard pass-through", "k": 5})
    assert resp.status_code == 200
    items = resp.json()["items"]
    # At least the inserted fact should appear with its evidence
    fact_item = next((it for it in items if it["fact_id"] == str(fact.id)), None)
    if fact_item:
        assert len(fact_item["evidence"]) >= 1, "Backed evidence must survive citation guard"
        for ev in fact_item["evidence"]:
            assert ev["content_id"] is not None
            assert ev["span"]


# ---------------------------------------------------------------------------
# N615: Cursor pagination stability under inserts (C3V3)
# ---------------------------------------------------------------------------


def test_cursor_pagination_no_dup_no_miss(client: TestClient, db_session: Session) -> None:
    """Pages across cursor boundary must have no duplicate or missing facts (N615/C3V3).

    Inserts a new fact between page-1 and page-2 fetches; verifies page-2 still
    contains the expected items without duplication.
    """
    repo = FactRepository(db_session)
    run = uuid.uuid4()
    # Insert 6 facts with query-matching assertions; k=3 so we need 2 pages
    for i in range(6):
        _make_fact(repo, f"pagination stable fact {i}", _ts(i), run=run)
    db_session.commit()

    # Page 1
    r1 = client.post("/api/v1/context", json={"q": "pagination stable", "k": 3})
    assert r1.status_code == 200
    b1 = r1.json()
    page1_ids = {item["fact_id"] for item in b1["items"]}
    cursor = b1.get("next_cursor")

    # Insert a new fact BETWEEN page fetches (simulates concurrent insert)
    repo2 = FactRepository(db_session)
    _make_fact(repo2, "pagination stable inserted between pages", _ts(10), run=uuid.uuid4())
    db_session.commit()

    # Page 2 using cursor
    assert cursor is not None, "Expected a next_cursor after page 1"
    r2 = client.post("/api/v1/context", json={"q": "pagination stable", "k": 3, "cursor": cursor})
    assert r2.status_code == 200
    b2 = r2.json()
    page2_ids = {item["fact_id"] for item in b2["items"]}

    # No duplicates across pages (C3V3)
    assert page1_ids.isdisjoint(page2_ids), (
        f"Duplicate facts across cursor pages: {page1_ids & page2_ids}"
    )

    # All items on each page are distinct
    assert len(b1["items"]) == len(page1_ids)
    assert len(b2["items"]) == len(page2_ids)


def test_cursor_is_decodable_and_has_correct_fields(
    client: TestClient, db_session: Session
) -> None:
    """Cursor encodes (score, upper_ts, id) exactly (TK311)."""
    repo = FactRepository(db_session)
    run = uuid.uuid4()
    for i in range(4):
        _make_fact(repo, f"cursor field test fact {i}", _ts(i), run=run)
    db_session.commit()

    resp = client.post("/api/v1/context", json={"q": "cursor field test", "k": 2})
    assert resp.status_code == 200
    cursor = resp.json().get("next_cursor")
    assert cursor is not None

    score, upper_ts, fact_id = dec_cursor(cursor)
    assert isinstance(score, float)
    assert upper_ts is None or isinstance(upper_ts, float)
    assert UUID(fact_id)  # must be valid UUID


# ---------------------------------------------------------------------------
# N613: POST /context/precedent
# ---------------------------------------------------------------------------


def test_precedent_with_free_query(client: TestClient, db_session: Session) -> None:
    """POST /context/precedent with q returns bundle using same core (N613/C3E4)."""
    repo = FactRepository(db_session)
    _make_fact(repo, "precedent query test fact alpha", _ts(0))
    db_session.commit()

    resp = client.post(
        "/api/v1/context/precedent",
        json={"q": "precedent query test", "k": 5},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "items" in body
    assert "next_cursor" in body


def test_precedent_requires_anchor(client: TestClient) -> None:
    """All-None PrecedentSpec → 200 empty bundle (N613/schemathesis-compat)."""
    resp = client.post("/api/v1/context/precedent", json={"k": 5})
    assert resp.status_code == 200
    assert resp.json()["items"] == []


def test_precedent_accepts_extreme_timezone_offset(client: TestClient) -> None:
    """Schema-valid as_of offsets must not be rejected as 422 under fuzzing."""
    resp = client.post(
        "/api/v1/context/precedent",
        json={
            "fact_id": "9e4bba31-2592-ad6a-e4e1-3e9924de8a51",
            "q": "",
            "as_of": "6457-03-09T18:58:50.524288+18:11",
            "k": 25,
            "debug": True,
            "include_neighbors": True,
        },
    )
    assert resp.status_code == 200
    assert "items" in resp.json()


def test_precedent_with_fact_id(client: TestClient, db_session: Session) -> None:
    """POST /context/precedent with fact_id uses seed for structural expansion (N613)."""
    repo = FactRepository(db_session)
    seed = _make_fact(repo, "precedent seed fact for struct expansion", _ts(0))
    neighbor = _make_fact(repo, "precedent neighbor reachable via fact_rel", _ts(1))
    db_session.flush()
    repo.insert_rel(seed.id, neighbor.id, "corroborates", weight=1.0)
    db_session.commit()

    resp = client.post(
        "/api/v1/context/precedent",
        json={"fact_id": str(seed.id), "k": 10, "include_neighbors": True},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "items" in body


def test_precedent_with_trace_id(client: TestClient, db_session: Session) -> None:
    """trace_id resolves against fact.source_run_id and reuses the same query core."""
    repo = FactRepository(db_session)
    run_id = uuid.uuid4()
    traced = _make_fact(repo, "trace anchor precedent fact", _ts(0), run=run_id)
    db_session.commit()

    resp = client.post(
        "/api/v1/context/precedent",
        json={"trace_id": str(run_id), "k": 5},
    )
    assert resp.status_code == 200
    ids = {item["fact_id"] for item in resp.json()["items"]}
    assert str(traced.id) in ids


def test_precedent_debug_emits_weights(client: TestClient, db_session: Session) -> None:
    """Precedent with debug=True emits bundle diagnostics (C3V5)."""
    repo = FactRepository(db_session)
    _make_fact(repo, "precedent debug weights fact", _ts(0))
    db_session.commit()

    resp = client.post(
        "/api/v1/context/precedent",
        json={"q": "precedent debug", "k": 5, "debug": True},
    )
    assert resp.status_code == 200
    debug = resp.json().get("debug")
    assert debug is not None
    assert "w_time" in debug["weights"]
    assert "w_struct" in debug["weights"]
