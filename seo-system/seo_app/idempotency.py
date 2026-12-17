"""Idempotency-Key on every POST that creates something (blueprint 3, D-040, D-058).

Inside the request's own transaction:
  1. insert (tenant_id, key) with a hash of method + path + body. A concurrent
     request with the same key blocks on the primary key until the first commits.
  2. If the key already exists with the same hash, return the stored response
     unchanged (`Idempotent-Replayed: true`); with a different hash, 409
     idempotency_conflict.
  3. After the handler succeeds, store its status and body in the same transaction.

Only successful (2xx) responses are stored. A request that failed rolled back
everything, the key included, so sending it again simply runs it again.
"""
from __future__ import annotations

import hashlib
import json

from fastapi import Request
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb

from seo_app.errors import ApiError

HEADER = "Idempotency-Key"
MAX_KEY_LEN = 200


def request_hash(method: str, path: str, body: dict | None) -> str:
    canon = json.dumps(body or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(f"{method} {path}\n{canon}".encode()).hexdigest()


def require_key(request: Request) -> str:
    key = (request.headers.get(HEADER) or "").strip()
    if not key:
        raise ApiError("invalid_request", {"reason": "idempotency_key_required", "header": HEADER})
    if len(key) > MAX_KEY_LEN:
        raise ApiError("invalid_request", {"reason": "idempotency_key_too_long",
                                           "max_length": MAX_KEY_LEN})
    return key


def begin(conn, request: Request, key: str, body: dict | None) -> JSONResponse | None:
    """Reserve the key. Returns the stored response to replay, or None to proceed."""
    h = request_hash(request.method, request.url.path, body)
    inserted = conn.execute(
        "insert into idempotency_keys (tenant_id, key, method, path, request_hash)"
        " values (%s,%s,%s,%s,%s) on conflict do nothing returning key",
        (request.state.tenant_id, key, request.method, request.url.path, h)).fetchone()
    if inserted:
        return None
    row = conn.execute("select request_hash, status_code, response_body from idempotency_keys"
                       " where tenant_id = %s and key = %s",
                       (request.state.tenant_id, key)).fetchone()
    if row[0] != h:
        raise ApiError("idempotency_conflict", {"reason": "key_used_for_a_different_request"})
    return JSONResponse(row[2], status_code=row[1], headers={"Idempotent-Replayed": "true"})


def finish(conn, request: Request, key: str, status: int, body: dict,
           resource_id: str | None = None) -> None:
    conn.execute("update idempotency_keys set status_code = %s, response_body = %s,"
                 " resource_id = %s where tenant_id = %s and key = %s",
                 (status, Jsonb(body), resource_id, request.state.tenant_id, key))
