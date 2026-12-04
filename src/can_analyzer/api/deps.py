"""Shared API dependencies: database session and API-key authentication."""

import hmac

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

from can_analyzer.config import get_settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(key: str | None = Security(api_key_header)) -> None:
    expected = get_settings().api_key
    if not key or not hmac.compare_digest(key, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing API key")
