from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException


def parse_uuid_or_404(raw_id: str, detail: str) -> UUID:
    """Keep path parsing deterministic: malformed ids collapse into the 404 path."""
    try:
        return UUID(raw_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=detail) from exc
