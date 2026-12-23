"""구조화 요청/예외 로깅.

모든 요청을 한 줄 JSON(`event=request`)으로 남기고, 처리 중 예외가 나면
스택과 함께 `event=unhandled_error`를 남긴다. 로그 수집기에서 바로 파싱할 수 있다.
"""
from __future__ import annotations

import json
import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware

log = logging.getLogger("flow_plan.request")
errlog = logging.getLogger("flow_plan.error")


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            errlog.exception(
                json.dumps(
                    {
                        "event": "unhandled_error",
                        "method": request.method,
                        "path": request.url.path,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    },
                    ensure_ascii=False,
                )
            )
            raise
        log.info(
            json.dumps(
                {
                    "event": "request",
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "user_id": getattr(request.state, "user_id", None),
                },
                ensure_ascii=False,
            )
        )
        return response
