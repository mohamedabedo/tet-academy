"""RFC 7807 problem responses with the system's error codes (blueprint 3.1, D-018).

Every error the API returns has the same shape:

    {"type": "/errors/run-already-active", "title": "...", "status": 409,
     "code": "run_already_active", "detail": {...}, "trace_id": "..."}

`detail` is an object, as in the blueprint's example (RFC 7807 allows
extension members; clients read `code`, never `title`). `title` is Arabic,
written for the screen. A 500 never exposes the cause: its detail is empty and
the trace id points to the server log.
"""
from __future__ import annotations

import logging
import uuid

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("seo_app")

PROBLEM_JSON = "application/problem+json"

# code -> (HTTP status, Arabic title). The mandatory list from blueprint 3.1,
# plus the codes D-018 adds, plus invalid_request / answers_closed / internal_error (D-058).
CODES: dict[str, tuple[int, str]] = {
    "invalid_request": (400, "الطلب غير صالح"),
    "invalid_url": (400, "الرابط غير صالح"),
    "approval_requires_reviewer": (400, "الموافقة تحتاج مراجعًا مسمّى"),
    "unauthorized": (401, "يجب تسجيل الدخول"),
    "not_found": (404, "غير موجود"),
    "run_already_active": (409, "يوجد تشغيل نشط لهذا الموقع"),
    "illegal_transition": (409, "لا يمكن تنفيذ هذا الإجراء في حالة التشغيل الحالية"),
    "artefact_not_ready": (409, "المخرج لم يُبنَ بعد أو لم يُعتمد"),
    "idempotency_conflict": (409, "مفتاح التكرار مستخدم لطلب مختلف"),
    "answers_closed": (409, "لا يمكن إضافة إجابات في حالة التشغيل الحالية"),
    "robots_disallow": (422, "ملف robots.txt يمنع الفحص"),
    "claims_invalid": (422, "النص يحتوي أرقامًا بلا مصدر"),
    "unbound_placeholder": (422, "رقم في المخرج بلا مصدر"),
    "evidence_missing": (422, "الدليل غير موجود"),
    "budget_exceeded": (429, "تجاوز سقف تكلفة التشغيل"),
    "quota_exceeded": (429, "تجاوز الحد المسموح"),
    "site_unreachable": (502, "تعذّر الوصول إلى الموقع"),
    "stage_failed": (502, "فشلت مرحلة من مراحل التشغيل"),
    "internal_error": (500, "حدث خطأ غير متوقع"),
}


class ApiError(Exception):
    def __init__(self, code: str, detail: dict | None = None, *, headers: dict | None = None):
        if code not in CODES:
            raise ValueError(f"unknown error code {code}")
        super().__init__(code)
        self.code, self.detail, self.headers = code, detail or {}, headers or {}

    @property
    def status(self) -> int:
        return CODES[self.code][0]


def trace_id(request: Request) -> str:
    tid = getattr(request.state, "trace_id", None)
    if not tid:
        tid = request.state.trace_id = uuid.uuid4().hex
    return tid


def problem(request: Request, code: str, detail: dict | None = None,
            headers: dict | None = None) -> JSONResponse:
    status, title = CODES[code]
    tid = trace_id(request)
    body = {"type": f"/errors/{code.replace('_', '-')}", "title": title, "status": status,
            "code": code, "detail": detail or {}, "trace_id": tid}
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON,
                        headers={"X-Trace-Id": tid, **(headers or {})})


def install(app) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        return problem(request, exc.code, exc.detail, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        errors = [{"field": ".".join(str(p) for p in e.get("loc", ())[1:]) or None,
                   "message": e.get("msg")} for e in exc.errors()]
        return problem(request, "invalid_request", {"errors": errors})

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            return problem(request, "not_found", {"path": request.url.path})
        if exc.status_code == 405:
            return problem(request, "invalid_request", {"method": request.method})
        return problem(request, "internal_error")

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        log.exception("unhandled error trace_id=%s", trace_id(request))
        return problem(request, "internal_error")
