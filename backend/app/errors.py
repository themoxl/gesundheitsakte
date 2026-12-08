"""Uniform API errors: ``{"detail": {"code": "...", "message": "...", ...extra}}``.

``code`` is a stable machine-readable snake_case string (the frontend translates it via i18n key
``errors.<code>`` and falls back to ``message``). ``message`` is a short English technical text and must
never contain health values or document text.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger(__name__)


class ApiError(HTTPException):
    def __init__(self, status_code: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(status_code=status_code, detail={"code": code, "message": message, **extra})
        self.code = code


def not_found(what: str = "entry") -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


def forbidden(message: str = "Access denied", code: str = "forbidden") -> ApiError:
    return ApiError(403, code, message)


def bad_request(code: str, message: str, **extra: Any) -> ApiError:
    return ApiError(400, code, message, **extra)


def conflict(code: str, message: str, **extra: Any) -> ApiError:
    return ApiError(409, code, message, **extra)


def _http_code(status: int) -> str:
    return {
        400: "bad_request",
        401: "not_authenticated",
        403: "forbidden",
        404: "not_found",
        405: "method_not_allowed",
        409: "conflict",
        413: "payload_too_large",
        415: "unsupported_media_type",
        422: "validation_error",
        429: "too_many_requests",
        501: "not_implemented",
    }.get(status, f"http_{status}")


async def _http_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    detail = exc.detail
    if not (isinstance(detail, dict) and "code" in detail):
        detail = {"code": _http_code(exc.status_code), "message": str(detail)}
    headers = getattr(exc, "headers", None)
    return JSONResponse({"detail": jsonable_encoder(detail)}, status_code=exc.status_code, headers=headers)


async def _validation_handler(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors = []
    for error in exc.errors():
        # Never echo submitted values back (they may be health data).
        errors.append({"loc": list(error.get("loc", ())), "msg": error.get("msg", ""), "type": error.get("type", "")})
    body = {"detail": {"code": "validation_error", "message": "Invalid input", "errors": errors}}
    return JSONResponse(body, status_code=422)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
