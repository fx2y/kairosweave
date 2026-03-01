"""Content ingest + retrieval routes.

Immutability contract (TK09): no PUT/PATCH/DELETE exposed.
Metadata adjustments happen via events; derived views reflect them.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Annotated, Any, cast

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response
from kairosweave.api.deps import get_content_service, get_session
from kairosweave.api.routes._ids import parse_uuid_or_404
from kairosweave.api.schemas import ContentIngestResponse, ContentResponse
from kairosweave.services.content import ContentIngestService
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

router = APIRouter(prefix="/content", tags=["content"])
MEDIA_TYPE_PATTERN = r"^[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+$"
URI_PATTERN = r"^[A-Za-z][A-Za-z0-9+.-]*://.+"


def _sanitize_text(raw: str) -> str:
    """Normalize user text for PG TEXT columns (strip NULL + invalid surrogates)."""
    return raw.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")


def _sanitize_meta(value: object) -> object:
    if isinstance(value, dict):
        return {
            (_sanitize_text(k) if isinstance(k, str) else k): _sanitize_meta(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_sanitize_meta(v) for v in value]
    if isinstance(value, str):
        return _sanitize_text(value)
    return value


def _normalize_uri(raw: str | None) -> str | None:
    if raw in (None, "", "None"):
        return None
    raw = _sanitize_text(raw)
    if not re.match(URI_PATTERN, raw):
        raise HTTPException(status_code=422, detail="invalid uri")
    return raw


def _normalize_source(raw: str | None) -> str | None:
    if raw in (None, "", "None"):
        return None
    return _sanitize_text(raw)


@router.post(
    "",
    responses={
        200: {"description": "Content already exists – idempotent no-op"},
        201: {"description": "Content ingested and stored"},
        400: {"description": "Malformed multipart body"},
        422: {"description": "Unprocessable Entity"},
    },
)
async def ingest_content(
    response: Response,
    file: Annotated[bytes, File(description="Raw file bytes")],
    media_type: str | None = Form(default="application/octet-stream"),
    meta: str | None = Form(default="{}"),
    source: str | None = Form(default=None),
    uri: str | None = Form(default=None),
    service: ContentIngestService = Depends(get_content_service),
    session: Session = Depends(get_session),
) -> ContentIngestResponse:
    """POST multipart file + optional meta JSON.

    Idempotent: same bytes → 200 with existing id; first upload → 201.
    meta is optional JSON; non-JSON values are treated as {}.
    """
    if not file:
        raise HTTPException(status_code=422, detail="file content required")

    raw_meta = "{}" if meta in (None, "", "None") else meta
    try:
        parsed_meta = json.loads(raw_meta)
    except (json.JSONDecodeError, ValueError):
        parsed_meta = {}
    sanitized_meta: object = _sanitize_meta(parsed_meta) if isinstance(parsed_meta, dict) else {}
    meta_dict = cast(dict[str, Any], sanitized_meta)

    if media_type in (None, "", "None") or not re.match(MEDIA_TYPE_PATTERN, media_type):
        media_type = "application/octet-stream"
    normalized_source = _normalize_source(source)
    normalized_uri = _normalize_uri(uri)

    try:
        record, created = service.ingest(
            data=file,
            media_type=media_type,
            meta=meta_dict,
            source=normalized_source,
            uri=normalized_uri,
        )
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except (BotoCoreError, ClientError) as exc:
        session.rollback()
        log.exception("blob store unavailable")
        raise HTTPException(status_code=503, detail="blob store unavailable") from exc
    except SQLAlchemyError as exc:
        session.rollback()
        log.exception("ingest rejected")
        raise HTTPException(status_code=422, detail="ingest rejected") from exc
    except Exception:
        session.rollback()
        log.exception("ingest failed")
        raise

    response.status_code = 201 if created else 200
    return ContentIngestResponse(id=record.id, sha256=record.sha256, created=created)


@router.get(
    "/{content_id}",
    response_model=ContentResponse,
    responses={404: {"description": "Content not found"}},
)
def get_content(
    content_id: str,
    service: ContentIngestService = Depends(get_content_service),
) -> ContentResponse:
    """Retrieve content metadata + presigned blob URL."""
    record = service.get_by_id(parse_uuid_or_404(content_id, "content not found"))
    if record is None:
        raise HTTPException(status_code=404, detail="content not found")
    url = service.get_url(record.s3_key)
    return ContentResponse(
        id=record.id,
        sha256=record.sha256,
        media_type=record.media_type,
        bytes=record.bytes,
        url=url,
        source=record.source,
        uri=record.uri,
        meta=record.meta,
        created_at=record.created_at,
    )
