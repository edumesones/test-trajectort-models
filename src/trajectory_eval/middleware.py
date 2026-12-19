"""Pure ASGI middleware for the API: request ids + access logs, and a request-body cap.

Pure ASGI rather than ``BaseHTTPMiddleware``: no extra task per request, and the
body cap can act on the stream as it arrives.
"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import HTTPException, status
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from trajectory_eval.observability import bind_request_context, reset_request_context

logger = logging.getLogger("trajectory_eval.http")

REQUEST_ID_HEADER = "x-request-id"


class RequestContextMiddleware:
    """Gives every request an id (Vercel's ``x-vercel-id`` when present), returns it as
    ``X-Request-Id``, adds it to every log record of the request and logs one access line.

    Unhandled exceptions are logged with their traceback and answered with a generic
    JSON 500: no stack trace or exception text ever reaches the client.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = (Headers(scope=scope).get("x-vercel-id") or uuid.uuid4().hex)[:200]
        token = bind_request_context(request_id=request_id)
        start = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_with_id(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                MutableHeaders(scope=message).append(REQUEST_ID_HEADER, request_id)
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            status_code = 500
            logger.exception("unhandled error")
            if response_started:  # too late for a clean response; let the server abort it
                raise
            response = JSONResponse(
                {"detail": "Internal server error", "request_id": request_id},
                status_code=500,
                headers={REQUEST_ID_HEADER: request_id},
            )
            await response(scope, receive, send)
        finally:
            logger.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                },
            )
            reset_request_context(token)


class BodySizeLimitMiddleware:
    """Rejects request bodies over ``max_bytes`` with 413.

    Declared ``Content-Length`` is checked up front; chunked bodies are counted as they
    stream in (the 413 is raised as an ``HTTPException`` from ``receive``, which FastAPI
    propagates while reading the body).
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length")
        if declared is not None:
            if not declared.isdigit():
                await JSONResponse({"detail": "Invalid Content-Length"}, 400)(scope, receive, send)
                return
            if int(declared) > self.max_bytes:
                await self._too_large()(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, self._detail())
            return message

        await self.app(scope, limited_receive, send)

    def _detail(self) -> str:
        return f"Request body too large (max {self.max_bytes} bytes)."

    def _too_large(self) -> JSONResponse:
        return JSONResponse({"detail": self._detail()}, status.HTTP_413_CONTENT_TOO_LARGE)
