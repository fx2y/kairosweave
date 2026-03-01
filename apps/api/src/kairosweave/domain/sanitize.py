"""Shared JSON sanitization utility (boy-scout extract from services/events.py).

Strips NULL bytes and invalid UTF-8 surrogates from any JSON-like structure.
Used by: services/events.py, services/entity.py (via _sanitize_props), domain/fact_canon.py.
"""

from __future__ import annotations


def sanitize_json(value: object) -> object:
    """Recursively strip \\x00 + invalid surrogates from all strings in JSON-like structure.

    Handles dict (keys + values), list, and str. Other types passed through.
    D36 pattern: null bytes + surrogate garbage rejected by PG TEXT/JSONB.
    """
    if isinstance(value, dict):
        return {
            (sanitize_json(k) if isinstance(k, str) else k): sanitize_json(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [sanitize_json(v) for v in value]
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")
    return value
