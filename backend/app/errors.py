"""Typed application errors and unified error payload helpers."""
from __future__ import annotations

from typing import Any


class AppError(Exception):
    """An error that is safe to show to the end user."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


class NotFoundError(AppError):
    def __init__(self, message: str = "资源不存在", code: str = "not_found") -> None:
        super().__init__(404, code, message)


class ValidationAppError(AppError):
    def __init__(self, message: str, code: str = "validation_error", details: Any | None = None) -> None:
        super().__init__(422, code, message, details)


class ConflictError(AppError):
    def __init__(self, message: str, code: str = "conflict", details: Any | None = None) -> None:
        super().__init__(409, code, message, details)


def error_payload(code: str, message: str, details: Any | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"error": {"code": code, "message": message}}
    if details is not None:
        payload["error"]["details"] = details
    return payload
