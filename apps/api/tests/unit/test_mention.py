"""Unit tests for mention extraction + persistence (N511/N512/N513 / G-CY1C-01).

TK13: regex extractor is pure – same input yields byte-identical output.
ST14: MentionService.extract_and_persist is idempotent (ON CONFLICT DO NOTHING).
Reuses MagicMock pattern from test_content_service.py (no DB/network).
"""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock

from kairosweave.domain.mention import (
    CONFIDENCE_EMAIL,
    CONFIDENCE_URL,
    MentionCandidate,
    NoopExtractor,
    RegexExtractor,
)
from kairosweave.infra.db.models import EntityRecord, MentionRecord
from kairosweave.services.mention import MentionService

# ---------------------------------------------------------------------------
# N511: RegexExtractor – pure function determinism
# ---------------------------------------------------------------------------


def test_regex_extracts_email_span() -> None:
    text = "Contact alice@example.com for info."
    candidates = RegexExtractor().extract(text)
    assert len(candidates) == 1
    c = candidates[0]
    assert c.surface == "alice@example.com"
    assert c.entity_type == "Person"
    assert c.entity_props == {"email": "alice@example.com"}
    assert c.method == "deterministic"
    assert c.confidence == CONFIDENCE_EMAIL
    assert text[c.span_start : c.span_end] == c.surface


def test_regex_extracts_url_span() -> None:
    text = "Visit https://example.org for more."
    candidates = RegexExtractor().extract(text)
    assert len(candidates) == 1
    c = candidates[0]
    assert c.surface == "https://example.org"
    assert c.entity_type == "Organization"
    assert c.entity_props == {"url": "https://example.org"}
    assert c.method == "deterministic"
    assert c.confidence == CONFIDENCE_URL
    assert text[c.span_start : c.span_end] == c.surface


def test_regex_extracts_both_ordered_by_span() -> None:
    text = "See https://acme.com and email bob@acme.com done."
    candidates = RegexExtractor().extract(text)
    # URL appears before email in text → should be first after sort
    assert len(candidates) == 2
    assert candidates[0].span_start < candidates[1].span_start


def test_regex_determinism_byte_identical() -> None:
    """Same input twice → byte-identical output list (TK13)."""
    text = "alice@x.com https://y.org bob@z.net"
    a = RegexExtractor().extract(text)
    b = RegexExtractor().extract(text)
    assert a == b


def test_regex_no_matches_returns_empty() -> None:
    assert RegexExtractor().extract("no emails or urls here") == []


def test_regex_email_normalised_lowercase() -> None:
    text = "ALICE@EXAMPLE.COM"
    c = RegexExtractor().extract(text)[0]
    assert c.entity_props["email"] == "alice@example.com"


def test_regex_url_trailing_slash_stripped() -> None:
    text = "https://example.com/"
    c = RegexExtractor().extract(text)[0]
    assert not c.entity_props["url"].endswith("/")


# ---------------------------------------------------------------------------
# N512: NoopExtractor – protocol compliance + always-empty output
# ---------------------------------------------------------------------------


def test_noop_extractor_returns_empty() -> None:
    assert NoopExtractor().extract("alice@example.com") == []


def test_noop_extractor_protocol_compliance() -> None:
    from kairosweave.domain.mention import ExtractorProtocol

    assert isinstance(NoopExtractor(), ExtractorProtocol)
    assert isinstance(RegexExtractor(), ExtractorProtocol)


# ---------------------------------------------------------------------------
# N513: MentionService – idempotent persistence
# ---------------------------------------------------------------------------


def _make_entity_record(entity_id: uuid.UUID | None = None) -> EntityRecord:
    r = MagicMock(spec=EntityRecord)
    r.id = entity_id or uuid.uuid4()
    return r


def _make_mention_record(
    content_id: uuid.UUID,
    entity_id: uuid.UUID,
    span_start: int,
    span_end: int,
    surface: str,
    confidence: float,
    method: str,
) -> MentionRecord:
    r = MagicMock(spec=MentionRecord)
    r.content_id = content_id
    r.entity_id = entity_id
    r.span_start = span_start
    r.span_end = span_end
    r.surface = surface
    r.confidence = confidence
    r.method = method
    return r


def _build_service(
    entity_record: EntityRecord,
    upsert_return: MentionRecord,
) -> tuple[MentionService, MagicMock, MagicMock]:
    """Build MentionService with mocked repos; returns (service, mention_repo, entity_repo)."""
    mention_repo = MagicMock()
    entity_repo = MagicMock()
    event_repo = MagicMock()
    mention_repo.upsert.return_value = upsert_return
    entity_repo.get_by_canonical_key.return_value = None
    entity_repo.find_by_alias_exact.return_value = None
    entity_repo.find_by_alias_fuzzy.return_value = []
    entity_repo.create.return_value = entity_record
    entity_repo.add_alias.return_value = MagicMock()
    svc = MentionService(
        mention_repo=mention_repo,
        entity_repo=entity_repo,
        event_repo=event_repo,
    )
    return svc, mention_repo, entity_repo


def test_extract_and_persist_single_email() -> None:
    content_id = uuid.uuid4()
    entity_id = uuid.uuid4()
    entity_record = _make_entity_record(entity_id)
    upsert_return = _make_mention_record(
        content_id, entity_id, 8, 24, "alice@example.com", CONFIDENCE_EMAIL, "deterministic"
    )
    svc, mention_repo, _ = _build_service(entity_record, upsert_return)

    results = svc.extract_and_persist(content_id, "Contact alice@example.com done.")
    assert len(results) == 1
    mention_repo.upsert.assert_called_once()
    call_record: MentionRecord = mention_repo.upsert.call_args[0][0]
    assert call_record.surface == "alice@example.com"
    assert call_record.method == "deterministic"
    assert call_record.confidence == CONFIDENCE_EMAIL


def test_extract_and_persist_idempotent_on_second_call() -> None:
    """Processing same text twice calls upsert twice but repo handles conflict (ST14).

    MentionRepository.upsert is called each time; idempotency is DB-level.
    Service's contract: same (content_id, text) may call upsert multiple times.
    """
    content_id = uuid.uuid4()
    entity_id = uuid.uuid4()
    entity_record = _make_entity_record(entity_id)
    upsert_return = _make_mention_record(
        content_id, entity_id, 0, 17, "alice@example.com", CONFIDENCE_EMAIL, "deterministic"
    )
    svc, mention_repo, _ = _build_service(entity_record, upsert_return)

    text = "alice@example.com"
    svc.extract_and_persist(content_id, text)
    svc.extract_and_persist(content_id, text)
    # Both calls succeeded; upsert called twice; DB handles ON CONFLICT DO NOTHING
    assert mention_repo.upsert.call_count == 2


def test_extract_and_persist_no_candidates_returns_empty() -> None:
    content_id = uuid.uuid4()
    entity_id = uuid.uuid4()
    entity_record = _make_entity_record(entity_id)
    upsert_return = _make_mention_record(content_id, entity_id, 0, 0, "", 0.0, "deterministic")
    svc, mention_repo, _ = _build_service(entity_record, upsert_return)

    results = svc.extract_and_persist(content_id, "no entities here")
    assert results == []
    mention_repo.upsert.assert_not_called()


def test_optional_extractor_composes_additively() -> None:
    """Optional extractor results are appended to deterministic results."""
    content_id = uuid.uuid4()
    entity_id = uuid.uuid4()
    entity_record = _make_entity_record(entity_id)
    upsert_return = _make_mention_record(content_id, entity_id, 0, 0, "x", 0.9, "deterministic")
    mention_repo = MagicMock()
    entity_repo = MagicMock()
    event_repo = MagicMock()
    mention_repo.upsert.return_value = upsert_return
    entity_repo.get_by_canonical_key.return_value = None
    entity_repo.find_by_alias_exact.return_value = None
    entity_repo.find_by_alias_fuzzy.return_value = []
    entity_repo.create.return_value = entity_record
    entity_repo.add_alias.return_value = MagicMock()

    extra_candidate = MentionCandidate(
        span_start=0,
        span_end=4,
        surface="Acme",
        entity_type="Organization",
        entity_props={"name": "Acme"},
        method="llm",
        confidence=0.85,
    )
    optional = MagicMock()
    optional.extract.return_value = [extra_candidate]

    svc = MentionService(
        mention_repo=mention_repo,
        entity_repo=entity_repo,
        event_repo=event_repo,
        optional=optional,
    )

    # text yields 1 email from regex + 1 from optional
    text = "alice@example.com text"
    svc.extract_and_persist(content_id, text)
    assert mention_repo.upsert.call_count == 2  # 1 email + 1 optional
