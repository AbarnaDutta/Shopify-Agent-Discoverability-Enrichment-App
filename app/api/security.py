# app/api/security.py
import os
import hmac

from fastapi import Header, HTTPException

async def require_internal_secret(
    x_internal_secret: str | None = Header(default=None),
):
    expected = os.getenv("INTERNAL_API_SECRET")

    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Internal API authentication is not configured.",
        )

    if not x_internal_secret:
        raise HTTPException(
            status_code=401,
            detail="Missing internal authentication.",
        )

    if not hmac.compare_digest(
        x_internal_secret,
        expected,
    ):
        raise HTTPException(
            status_code=403,
            detail="Invalid internal authentication.",
        )