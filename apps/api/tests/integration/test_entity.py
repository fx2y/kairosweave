"""Entity integration tests: schema enforcement, resolution, merge, search (N441 / G-CY1B-01/02)."""

from __future__ import annotations

from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

VALID_CTX = "https://schema.org"


def _post(client: TestClient, **kw: object) -> tuple[dict, int]:
    payload = {"@context": VALID_CTX, "@type": "Person", **kw}
    resp = client.post("/api/v1/entity", json=payload)
    return resp.json(), resp.status_code


# ---------------------------------------------------------------------------
# G-CY1B-01: Schema.org enforcement (N411 / ST09)
# ---------------------------------------------------------------------------


def test_invalid_context_returns_422(client: TestClient) -> None:
    resp = client.post("/api/v1/entity", json={"@context": "http://example.com", "@type": "Person"})
    assert resp.status_code == 422


def test_invalid_type_returns_422(client: TestClient) -> None:
    resp = client.post("/api/v1/entity", json={"@context": VALID_CTX, "@type": "FictionalType"})
    assert resp.status_code == 422


def test_valid_entity_creates_201(client: TestClient) -> None:
    body, status = _post(client, props={"email": "alice-201@example.com", "name": "Alice"})
    assert status == 201
    assert body["created"] is True
    assert UUID(body["id"])


# ---------------------------------------------------------------------------
# G-CY1B-01: Canonical key collapse (TK10 / N412)
# ---------------------------------------------------------------------------


def test_duplicate_canonical_key_collapses(client: TestClient) -> None:
    """Same email → same entity id (201 then 200)."""
    email = "dedup-collapse@example.com"
    first, s1 = _post(client, props={"email": email})
    second, s2 = _post(client, props={"email": email})
    assert s1 == 201
    assert s2 == 200
    assert first["id"] == second["id"]
    assert second["created"] is False


def test_different_email_creates_new(client: TestClient) -> None:
    body1, _ = _post(client, props={"email": "unique-a@example.com"})
    body2, _ = _post(client, props={"email": "unique-b@example.com"})
    assert body1["id"] != body2["id"]


# ---------------------------------------------------------------------------
# Alias exact resolution (N422)
# ---------------------------------------------------------------------------


def test_exact_alias_resolves(client: TestClient) -> None:
    """Entity with name resolves to same id on duplicate create."""
    first, _ = _post(client, props={"name": "UniqueLabelForAlias"})
    second, s2 = _post(client, props={"name": "UniqueLabelForAlias"})
    assert s2 == 200
    assert first["id"] == second["id"]


# ---------------------------------------------------------------------------
# G-CY1B-01: GET entity (N431)
# ---------------------------------------------------------------------------


def test_get_entity_returns_canonical(client: TestClient) -> None:
    created, _ = _post(client, props={"email": "get-canonical@example.com"})
    eid = created["id"]
    resp = client.get(f"/api/v1/entity/{eid}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == eid
    assert body["canonical_key"] == "email:get-canonical@example.com"


def test_get_entity_not_found(client: TestClient) -> None:
    resp = client.get("/api/v1/entity/00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404


def test_get_entity_malformed_id_returns_404(client: TestClient) -> None:
    resp = client.get("/api/v1/entity/not-a-uuid")
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# G-CY1B-02: Search (N432 / ST11 / TK12)
# ---------------------------------------------------------------------------


def test_search_endpoint_returns_200(client: TestClient) -> None:
    resp = client.get("/api/v1/entity/search", params={"q": "test"})
    assert resp.status_code == 200
    assert "results" in resp.json()


def test_search_empty_query_returns_422(client: TestClient) -> None:
    resp = client.get("/api/v1/entity/search", params={"q": ""})
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# G-CY1B-02: Merge redirect (N423 / ST12 / TK11) – service-layer tests
# ---------------------------------------------------------------------------


def test_merge_redirect_queryable(db_session: Session) -> None:
    """After merge, old id resolves to canonical via redirect (TK11)."""
    from kairosweave.api.schemas import EntityIn
    from kairosweave.infra.db.repositories.entity import EntityRepository
    from kairosweave.infra.db.repositories.events import EventRepository
    from kairosweave.services.entity import EntityCommandService

    repo = EntityRepository(db_session)
    svc = EntityCommandService(repo, EventRepository(db_session), fuzzy_threshold=0.3)

    e_from, _ = svc.create_or_resolve(
        EntityIn.model_validate(
            {"@context": VALID_CTX, "@type": "Person", "props": {"email": "mfrom@merge.test"}}
        )
    )
    e_to, _ = svc.create_or_resolve(
        EntityIn.model_validate(
            {"@context": VALID_CTX, "@type": "Person", "props": {"email": "mto@merge.test"}}
        )
    )
    db_session.flush()

    svc.merge(e_from.id, e_to.id)
    db_session.flush()

    # Old id must resolve to canonical (TK11)
    canonical = repo.resolve_canonical(e_from.id)
    assert canonical is not None
    assert canonical.id == e_to.id


def test_merge_emits_entity_merged_event(db_session: Session) -> None:
    """entity.merged event persisted after merge (N423)."""
    from kairosweave.api.schemas import EntityIn
    from kairosweave.infra.db.repositories.entity import EntityRepository
    from kairosweave.infra.db.repositories.events import EventRepository
    from kairosweave.services.entity import EntityCommandService

    ev_repo = EventRepository(db_session)
    svc = EntityCommandService(EntityRepository(db_session), ev_repo, fuzzy_threshold=0.3)

    e_from, _ = svc.create_or_resolve(
        EntityIn.model_validate(
            {"@context": VALID_CTX, "@type": "Person", "props": {"email": "mf-evt@merge.test"}}
        )
    )
    e_to, _ = svc.create_or_resolve(
        EntityIn.model_validate(
            {"@context": VALID_CTX, "@type": "Person", "props": {"email": "mt-evt@merge.test"}}
        )
    )
    db_session.flush()

    svc.merge(e_from.id, e_to.id)
    db_session.flush()

    events = ev_repo.list(stream="entity.merged")
    matching = [e for e in events if str(e_from.id) in str(e.payload)]
    assert len(matching) >= 1


# ---------------------------------------------------------------------------
# G-CY1B-02: Fuzzy search service layer + score ordering (TK12)
# ---------------------------------------------------------------------------


def test_search_returns_fuzzy_match(db_session: Session) -> None:
    """Trigram search returns alias matches with descending scores (TK12)."""
    from kairosweave.api.schemas import EntityIn
    from kairosweave.infra.db.repositories.entity import EntityRepository
    from kairosweave.infra.db.repositories.events import EventRepository
    from kairosweave.services.entity import EntityCommandService

    svc = EntityCommandService(
        EntityRepository(db_session), EventRepository(db_session), fuzzy_threshold=0.2
    )
    svc.create_or_resolve(
        EntityIn.model_validate(
            {"@context": VALID_CTX, "@type": "Organization", "props": {"name": "Acme Corporation"}}
        )
    )
    db_session.flush()

    results = svc.search("Acme Corp")
    assert len(results) >= 1
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True), "scores must be descending (TK12)"


# ---------------------------------------------------------------------------
# G-CY1B-02: Trigram index in EXPLAIN plan (N441 done_when)
# ---------------------------------------------------------------------------


def test_trigram_index_in_explain(db_session: Session) -> None:
    """EXPLAIN for alias % query must reference GIN index (N441)."""
    from sqlalchemy import text

    # Force planner away from seq-scan so index regressions are visible in CI.
    db_session.execute(text("SET enable_seqscan = off"))
    db_session.execute(text("SELECT set_limit(CAST(0.3 AS real))"))
    plan = db_session.execute(
        text("EXPLAIN SELECT entity_id, alias FROM entity_alias WHERE alias % 'test'")
    ).fetchall()
    plan_text = " ".join(str(r[0]) for r in plan)
    assert "ix_entity_alias_alias_trgm" in plan_text, f"Unexpected plan: {plan_text}"
