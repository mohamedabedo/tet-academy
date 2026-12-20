"""Authentication for v1 (D-014) and the tenant middleware (non-negotiable 4).

* HS256 JWT with {tenant_id, user_id, exp}, issued by `python -m seo_app.cli issue-token`.
  The signing key comes only from the environment (JWT_SECRET).
* `TenantMiddleware` verifies the token on every request and puts the tenant and
  user on `request.state`. Every database transaction the API opens sets
  app.tenant_id from there (seo_app.deps.tx), so RLS scopes all queries. A request
  without a valid token never reaches a handler.
* The browser's EventSource cannot send headers, so the run events stream (only)
  also accepts the token as `?access_token=` (D-060).
"""
from __future__ import annotations

import time
import uuid

import jwt
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from seo_app.errors import problem

ALGORITHM = "HS256"
DEFAULT_TTL_S = 12 * 3600
PUBLIC_PATHS = {"/health", "/openapi.json", "/docs", "/docs/oauth2-redirect"}
MIN_SECRET_LEN = 32


def _check_secret(secret: str) -> str:
    if not secret or len(secret) < MIN_SECRET_LEN:
        raise RuntimeError(f"JWT_SECRET must be set and at least {MIN_SECRET_LEN} characters")
    return secret


def issue_token(secret: str, *, tenant_id, user_id, ttl_s: int = DEFAULT_TTL_S) -> str:
    now = int(time.time())
    return jwt.encode({"tenant_id": str(uuid.UUID(str(tenant_id))),
                       "user_id": str(uuid.UUID(str(user_id))),
                       "iat": now, "exp": now + ttl_s}, _check_secret(secret), algorithm=ALGORITHM)


class InvalidToken(Exception):
    pass


def decode_token(secret: str, token: str) -> tuple[str, str]:
    try:
        claims = jwt.decode(token, _check_secret(secret), algorithms=[ALGORITHM],
                            options={"require": ["exp", "tenant_id", "user_id"]})
        return str(uuid.UUID(claims["tenant_id"])), str(uuid.UUID(claims["user_id"]))
    except (jwt.PyJWTError, ValueError, KeyError, TypeError) as e:
        raise InvalidToken(str(e)) from e


def _token_from(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    if request.method == "GET" and request.url.path.endswith("/events"):
        return request.query_params.get("access_token")
    return None


class TenantMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, secret: str):
        super().__init__(app)
        self.secret = _check_secret(secret)

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        # The UI shell (screens 2, 4, 5, 7, 8) is static and holds no data; every call it
        # makes to /v1 carries the token.
        if path in PUBLIC_PATHS or path in ("/", "/app") or path.startswith("/app/"):
            return await call_next(request)
        token = _token_from(request)
        if not token:
            return problem(request, "unauthorized", {"reason": "missing_token"},
                           headers={"WWW-Authenticate": "Bearer"})
        try:
            request.state.tenant_id, request.state.user_id = decode_token(self.secret, token)
        except InvalidToken:
            return problem(request, "unauthorized", {"reason": "invalid_token"},
                           headers={"WWW-Authenticate": "Bearer"})
        return await call_next(request)
