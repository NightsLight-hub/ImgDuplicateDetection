"""Reject cross-site writes to the loopback service."""

from __future__ import annotations

from fastapi import HTTPException, Request


def authorize_write(request: Request, session_token: str) -> None:
    origin = request.headers.get("origin")
    if origin and origin == _expected_origin(request):
        return
    header = request.headers.get("x-session-token")
    if header and header == session_token:
        return
    raise HTTPException(status_code=403, detail="拒绝来源")


def _expected_origin(request: Request) -> str:
    host = request.url.hostname or "127.0.0.1"
    port = request.url.port
    if port:
        return f"{request.url.scheme}://{host}:{port}"
    return f"{request.url.scheme}://{host}"
