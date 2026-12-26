"""Limits and headers that hold for every request."""

from __future__ import annotations

from fastapi.exceptions import HTTPException, RequestValidationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}
# The page only uses its own files. "blob:" is the preview of the chosen photo.
POLICY = (
    "default-src 'self'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
API_PAGES = ("/docs", "/redoc")  # FastAPI loads these from a CDN, so the policy would leave them empty


async def invalid_input(_: Request, error: Exception) -> JSONResponse:
    """Say what is wrong without repeating the input, which may be private or, like NaN, not valid JSON."""
    assert isinstance(error, RequestValidationError)
    return JSONResponse({"detail": [{k: e[k] for k in ("type", "loc", "msg")} for e in error.errors()]}, 422)


class Guard:
    """Refuses large bodies before they are written to disk, and adds security headers."""

    def __init__(self, app: ASGIApp, max_body: int) -> None:
        self.app, self.max_body = app, max_body

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(HEADERS)
                if not path.startswith(API_PAGES):
                    headers["Content-Security-Policy"] = POLICY
                if path.startswith("/api/"):  # health details must not stay in a cache
                    headers["Cache-Control"] = "no-store"
            await send(message)

        too_large = f"The request is larger than {self.max_body // (1024 * 1024)} MB."
        length = Headers(scope=scope).get("content-length", "")
        if length.isdigit() and int(length) > self.max_body:
            await JSONResponse({"detail": too_large}, 413)(scope, receive, send_with_headers)
            return

        seen = 0

        async def counted() -> Message:  # a body sent in pieces does not state its length
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > self.max_body:
                raise HTTPException(413, too_large)
            return message

        await self.app(scope, counted, send_with_headers)
