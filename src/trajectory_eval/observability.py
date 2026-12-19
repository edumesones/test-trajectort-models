"""Structured JSON logging (one object per line, as Vercel's log drains expect).

Fields passed with ``logger.info("msg", extra={...})`` become top-level JSON keys.
The current request's id (and user, when authenticated) is added to every record
emitted while that request is being handled, including records from the service
layer, through a context variable set by the API middleware.
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any

ROOT_LOGGER = "trajectory_eval"

# A mutable dict per request: FastAPI runs sync code in a threadpool with a *copy* of
# the context, so values must be added by mutation, not by re-setting the variable.
_request_context: ContextVar[dict[str, Any] | None] = ContextVar("request_context", default=None)

_RESERVED = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {
    "message",
    "asctime",
}


def bind_request_context(**fields: Any) -> Token[dict[str, Any] | None]:
    return _request_context.set(dict(fields))


def reset_request_context(token: Token[dict[str, Any] | None]) -> None:
    _request_context.reset(token)


def update_request_context(**fields: Any) -> None:
    """Attach fields (e.g. the authenticated user) to the current request's log records."""
    ctx = _request_context.get()
    if ctx is not None:
        ctx.update(fields)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        payload.update(_request_context.get() or {})
        payload.update({k: v for k, v in record.__dict__.items() if k not in _RESERVED})
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    """Send the package's logs to stderr as JSON lines. Idempotent.

    Only the ``trajectory_eval`` logger tree is configured (and does not propagate),
    so whatever the hosting runtime does with the root logger cannot duplicate lines.
    """
    logger = logging.getLogger(ROOT_LOGGER)
    logger.setLevel(level.upper())
    if not any(getattr(h, "_trajectory_eval", False) for h in logger.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonFormatter())
        handler._trajectory_eval = True  # type: ignore[attr-defined]
        logger.addHandler(handler)
    logger.propagate = False
