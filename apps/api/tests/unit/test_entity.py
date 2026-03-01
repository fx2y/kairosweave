"""Unit tests for entity canonical key and Schema.org validation (N411 / N412 / G-CY1B-01)."""

from __future__ import annotations

import pytest
from kairosweave.api.schemas import ALLOWED_SCHEMA_ORG_TYPES, EntityIn
from kairosweave.services.entity import compute_canonical_key
from pydantic import ValidationError

# ---------------------------------------------------------------------------
# Schema.org validation (ST09)
# ---------------------------------------------------------------------------

VALID_CONTEXT = "https://schema.org"
VALID_TYPE = "Person"


def _entity(**kw: object) -> EntityIn:
    data = {"@context": VALID_CONTEXT, "@type": VALID_TYPE, **kw}
    return EntityIn.model_validate(data)


def test_valid_entity_parses() -> None:
    e = _entity(props={"email": "alice@example.com"})
    assert e.context == VALID_CONTEXT
    assert e.type == VALID_TYPE


def test_invalid_context_rejected() -> None:
    with pytest.raises(ValidationError, match="@context"):
        EntityIn.model_validate({"@context": "http://example.com", "@type": "Person"})


def test_invalid_type_rejected() -> None:
    with pytest.raises(ValidationError, match="@type"):
        EntityIn.model_validate({"@context": VALID_CONTEXT, "@type": "BogusType"})


@pytest.mark.parametrize("t", sorted(ALLOWED_SCHEMA_ORG_TYPES))
def test_all_allowed_types_parse(t: str) -> None:
    e = EntityIn.model_validate({"@context": VALID_CONTEXT, "@type": t})
    assert e.type == t


def test_context_subpath_valid() -> None:
    """https://schema.org/Person is also valid (prefix match)."""
    e = EntityIn.model_validate({"@context": "https://schema.org/Person", "@type": "Person"})
    assert e.context.startswith("https://schema.org")


# ---------------------------------------------------------------------------
# Canonical key normalization (ST10 / TK10 / N412)
# ---------------------------------------------------------------------------


def test_person_email_canonical() -> None:
    e = _entity(props={"email": "Alice@Example.COM"})
    key = compute_canonical_key(e)
    assert key == "email:alice@example.com"


def test_person_no_email_returns_none() -> None:
    e = _entity(props={"name": "Bob"})
    assert compute_canonical_key(e) is None


def test_org_url_canonical() -> None:
    e = EntityIn.model_validate(
        {"@context": VALID_CONTEXT, "@type": "Organization", "props": {"url": "https://Acme.ORG/"}}
    )
    key = compute_canonical_key(e)
    assert key == "url:https://acme.org"


def test_org_no_url_returns_none() -> None:
    e = EntityIn.model_validate(
        {"@context": VALID_CONTEXT, "@type": "Organization", "props": {"name": "Acme"}}
    )
    assert compute_canonical_key(e) is None


def test_place_always_none() -> None:
    e = EntityIn.model_validate(
        {"@context": VALID_CONTEXT, "@type": "Place", "props": {"url": "x", "email": "y"}}
    )
    assert compute_canonical_key(e) is None


def test_canonical_key_deterministic() -> None:
    e1 = _entity(props={"email": "same@example.com"})
    e2 = _entity(props={"email": "SAME@EXAMPLE.COM"})
    assert compute_canonical_key(e1) == compute_canonical_key(e2)
