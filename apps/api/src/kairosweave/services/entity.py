"""Entity command service: create/resolve/merge/search (N413 / D15 pattern)."""

from __future__ import annotations

from uuid import UUID

from kairosweave.api.schemas import EntityIn, EntitySearchItem
from kairosweave.infra.db.models import EntityRecord
from kairosweave.infra.db.repositories.entity import EntityRepository
from kairosweave.infra.db.repositories.events import EventRepository
from kairosweave.services.emit import emit


def _sanitize_str(v: object) -> object:
    """Strip null bytes from strings (PostgreSQL TEXT/JSONB rejects \\x00)."""
    return v.replace("\x00", "") if isinstance(v, str) else v


def _sanitize_props(props: object) -> object:
    """Recursively strip null bytes from all string keys+values in any JSON structure."""
    if isinstance(props, dict):
        return {
            (k.replace("\x00", "") if isinstance(k, str) else k): _sanitize_props(v)
            for k, v in props.items()
        }
    if isinstance(props, list):
        return [_sanitize_props(v) for v in props]
    return _sanitize_str(props)


def compute_canonical_key(entity_in: EntityIn) -> str | None:
    """Deterministic key derivation before fuzzy fallback (N412 / ST10 / TK10).

    Person + email  → email:<normalised>
    Organization + url → url:<normalised>
    All other combinations → None (fuzzy path).
    """
    props = entity_in.props
    if entity_in.type == "Person":
        email = props.get("email")
        if email and isinstance(email, str):
            return f"email:{email.strip().lower()}"
    if entity_in.type == "Organization":
        url = props.get("url")
        if url and isinstance(url, str):
            return f"url:{url.strip().lower().rstrip('/')}"
    return None


class EntityCommandService:
    """Orchestrates EntityRepository + emit; keeps routes thin (D15 / N413)."""

    def __init__(
        self,
        entity_repo: EntityRepository,
        event_repo: EventRepository,
        fuzzy_threshold: float = 0.3,
    ) -> None:
        self._entity = entity_repo
        self._events = event_repo
        self._threshold = fuzzy_threshold

    # ------------------------------------------------------------------
    # create_or_resolve (N413 / N422)
    # ------------------------------------------------------------------

    def create_or_resolve(self, entity_in: EntityIn) -> tuple[EntityRecord, bool]:
        """Resolver pipeline (TK10): canonical→alias-exact→fuzzy→create.

        Returns (record, created); caller commits.
        """
        canonical_key = compute_canonical_key(entity_in)

        # 1. deterministic exact match on canonical key
        if canonical_key:
            existing = self._entity.get_by_canonical_key(canonical_key)
            if existing is not None:
                return existing, False

        # 2. alias exact match (display name / label lookup)
        label = entity_in.props.get("name") or entity_in.props.get("label")
        if label and isinstance(label, str):
            existing = self._entity.find_by_alias_exact(label)
            if existing is not None:
                return existing, False

            # 3. fuzzy trigram fallback
            hits = self._entity.find_by_alias_fuzzy(label, self._threshold)
            if hits:
                entity_id, _alias, _score = hits[0]
                existing = self._entity.get_by_id(entity_id)
                if existing is not None:
                    return existing, False

        # 4. create new entity
        sanitized_props: dict = _sanitize_props(entity_in.props)  # type: ignore[assignment]
        record = self._entity.create(
            EntityRecord(
                context=entity_in.context,
                type=entity_in.type,
                canonical_key=canonical_key,
                props=sanitized_props,
            )
        )
        if label and isinstance(label, str):
            self._entity.add_alias(record.id, label)
        emit(
            "entity.created",
            {"entity_id": str(record.id), "type": entity_in.type},
            [str(record.id)],
            self._events,
        )
        return record, True

    # ------------------------------------------------------------------
    # merge (N423 / ST12 / TK11)
    # ------------------------------------------------------------------

    def merge(self, from_id: UUID, to_id: UUID) -> None:
        """Append-only merge: redirect + emit entity.merged.

        Never deletes merged entity (TK11); old id stays queryable via redirect.
        """
        self._entity.add_redirect(from_id, to_id)
        emit(
            "entity.merged",
            {"from": str(from_id), "to": str(to_id)},
            [str(from_id), str(to_id)],
            self._events,
        )

    # ------------------------------------------------------------------
    # search (N432 / ST11 / TK12)
    # ------------------------------------------------------------------

    def search(self, q: str) -> list[EntitySearchItem]:
        """Trigram similarity search; score desc, entity_id asc tie-break (TK12)."""
        hits = self._entity.find_by_alias_fuzzy(q, self._threshold)
        return [
            EntitySearchItem(entity_id=eid, alias=alias, score=score) for eid, alias, score in hits
        ]

    # ------------------------------------------------------------------
    # read helpers
    # ------------------------------------------------------------------

    def get_by_id(self, entity_id: UUID) -> EntityRecord | None:
        return self._entity.resolve_canonical(entity_id)
