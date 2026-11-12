from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from app.security.google_accounts import AuthorizationFailure, GoogleAccountService


COOKIE_NAME = "cos_browser_session"


def safe_headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-store, private",
        "Pragma": "no-cache",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }


def canonical_origin(request: Request) -> str:
    return request.app.state.config.public_origin


def host_is_canonical(request: Request) -> bool:
    expected = urlsplit(canonical_origin(request)).netloc
    return request.headers.get("host", "").lower() == expected.lower()


def origin_is_canonical(request: Request) -> bool:
    return request.headers.get("origin") == canonical_origin(request)


def wrong_host_response(request: Request) -> JSONResponse:
    return JSONResponse(
        {"error": "canonical_host_required", "canonical_origin": canonical_origin(request)},
        status_code=421,
        headers=safe_headers(),
    )


def error_response(code: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status_code, headers=safe_headers())


def set_session_cookie(response: Response, request: Request, session_id: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=session_id,
        max_age=30 * 60,
        httponly=True,
        secure=urlsplit(canonical_origin(request)).scheme == "https",
        samesite="lax",
        path="/",
    )


def account_service(request: Request) -> GoogleAccountService:
    return request.app.state.google_accounts


def issue_browser_session(request: Request) -> tuple[str, str, bool]:
    return account_service(request).browser_session(request.cookies.get(COOKIE_NAME))


def csrf_valid(request: Request, token: str) -> bool:
    return account_service(request).csrf_matches(request.cookies.get(COOKIE_NAME), token)
